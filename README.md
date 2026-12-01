# TSPU Exporter

Мониторинг возможной региональной фильтрации собственных публичных IP-адресов через [побрили.рф](https://побрили.рф). Интеграция реализована по двум предоставленным ответам API; живой HTTP-запрос и метод POST пока не проверены. Вердикт не является доказательством блокировки ТСПУ.

## Архитектура

```mermaid
flowchart LR
  A[Побрили.рф API] --> B[Exporter]
  B -->|/metrics| C[Prometheus]
  C --> D[Grafana Alerting]
  D --> E[Alertmanager]
  E --> F[Telegram]
```

Exporter последовательно опрашивает цели, хранит последний результат в памяти. Scrape не запускает проверку. Подозрение выставляется только при валидном успешном зарубежном TLS, валидной российской пробе, отказе TLS в РФ и вердикте `blocked` или `blocked_tls`. При неизвестном результате метрика подозрения отсутствует. `failed=true` не считается блокировкой. `clean` с успешным TLS даёт 0 при успешной контрольной пробе.

## Быстрый старт

Замените тестовый IP в config.yml на собственный публичный IP. Docker Compose запускает только exporter.

```bash
docker compose up -d --build
docker compose logs -f tspu-exporter
curl -fsS http://127.0.0.1:9808/metrics
```

## Конфигурация

```yaml
check_interval: 300
check_timeout: 60
max_result_age: 420
request_spacing: 2
exporter_port: 9808
targets:
  - name: production
    address: '192.0.2.10'
  - name: api
    address: '192.0.2.11'
```

Адреса в примере зарезервированы для документации. Только IP и порт 443; домены, произвольные порты и SNI пока не подтверждены. Имена целей уникальны. `check_interval` — минимальная длительность цикла; при большом числе целей фактический интервал может быть больше. `request_spacing` — пауза между запросами. `check_timeout` — timeout requests, не абсолютный дедлайн. `max_result_age` — допустимый возраст результата по `checked_at`, секунды. При изменении порога также измените 420 в правилах. `exporter_port` требует соответствующего изменения mapping и scrape. После изменения YAML перезапустите контейнер. `PROBE_API_URL` можно переопределить в .env.

## API

```http
POST https://xn--90aoalmfj.xn--p1ai/api/check
Content-Type: application/json
```

```json
{"ip":"192.0.2.10"}
```

Парсер использует `ip`, `port`, `ru[]`, `world`, `checked_at`, `verdict`; для точек — `label`, `failed`, `icmp.alive`, `tls.tcp_open`, `tls.handshake`, дополнительные числовые поля. Проверяет совпадение IP и порта, уникальность точек, булевы поля и временную метку. Метод POST и JSON — предположение по предоставленному payload.

## Метрики

Все прикладные метрики — Gauge. Метки `job`, `instance` добавляет Prometheus.

| Метрика | Метки | Значение |
|---|---|---|
| `tspu_probe_tls_success` | target, region, probe | 0/1 TLS handshake |
| `tspu_probe_tcp_success` | target, region, probe | 0/1 TCP |
| `tspu_probe_icmp_success` | target, region, probe | 0/1 ICMP |
| `tspu_probe_valid` | target, region, probe | 0/1 выполнение пробы |
| `tspu_probe_icmp_loss_percent` | target, region, probe | Потери, % |
| `tspu_probe_icmp_rtt_seconds` | target, region, probe | Средний RTT, секунды; при отсутствии ответа 0 от API не является измеренной задержкой |
| `tspu_probe_tls_duration_seconds` | target, region, probe | Длительность попытки TLS, секунды |
| `tspu_probe_verdict` | target, region, probe, verdict | 1 для текущего вердикта |
| `tspu_target_verdict` | target, verdict | 1 для общего вердикта API |
| `tspu_block_suspected` | target, probe | 0/1, только определимые российские пробы |
| `tspu_check_success` | target | 0/1 валидность ответа API |
| `tspu_last_success_timestamp_seconds` | target | Unix timestamp из checked_at, 0 до первого успеха |
| `tspu_check_duration_seconds` | target | Длительность запроса, секунды |

Вердикты `clean`, `blocked`, `blocked_tls`, остальные нормализуются в `unknown`. `region` — RU или FOREIGN. При ошибке API измерения исчезают; timestamp последнего успеха сохраняется. При failed отдельной пробы остаётся её `probe_valid=0`, остальные измерения отсутствуют. Исчезновение series не равно восстановлению.

```prometheus
tspu_probe_tcp_success{target="production",region="RU",probe="MTS"} 0
tspu_probe_tls_success{target="production",region="FOREIGN",probe="Зарубеж"} 1
tspu_probe_verdict{target="production",region="RU",probe="MTS",verdict="blocked"} 1
tspu_block_suspected{target="production",probe="MTS"} 1
```

## Prometheus

Добавьте в существующий `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: tspu-exporter
    scrape_interval: 30s
    static_configs:
      - targets: ['tspu-exporter:9808']
```

DNS-имя работает при общей Docker-сети. Для Prometheus на том же хосте вне Docker используйте `127.0.0.1:9808`. Для отдельного контейнера подключите оба сервиса к общей Docker-сети; `localhost` внутри Prometheus указывает на сам Prometheus. Для удалённого Prometheus обеспечьте приватную сетевую доступность и защиту endpoint — встроенной аутентификации нет.

Проверьте конфигурацию `promtool check config prometheus.yml`, примените её и убедитесь в разделе Targets, что exporter имеет состояние UP.

## Grafana

Подключите Prometheus как data source. Примеры панелей (PromQL):

| Панель | Выражение | Тип |
|---|---|---|
| TLS по регионам и точкам | `tspu_probe_tls_success` | State timeline |
| ICMP по точкам | `tspu_probe_icmp_success` | State timeline |
| Число подозрительных точек | `sum by (job, instance, target) (tspu_block_suspected)` | Stat |
| Доля успешных TLS в РФ, % | `100 * avg by (job, instance, target) (tspu_probe_tls_success{region="RU"})` | Time series |
| Возраст последнего результата | `time() - tspu_last_success_timestamp_seconds` | Time series, seconds |
| Время проверки | `tspu_check_duration_seconds` | Time series, seconds |
| Состояние exporter | `up{job="tspu-exporter"}` | Stat |

Для бинарных панелей настройте value mappings: 1 = OK, 0 = FAIL, No data = Unknown. Для `tspu_block_suspected` наоборот: 1 = Suspected, 0 = Not suspected.

## Примеры алертов

При интервале проверки 300 секунд и timeout 60 секунд порог свежести 420 секунд используется как стартовое значение. При изменении расписания скорректируйте его с запасом на задержки. `for` — время непрерывного выполнения условия, а не точное число независимых проверок.

### 1. Подозрение на региональную блокировку (warning, 10m)

```promql
(tspu_block_suspected == 1)
and on(job, instance, target) (tspu_check_success == 1)
and on(job, instance, target)
  (time() - tspu_last_success_timestamp_seconds < 420)
```

### 2. Подозрение минимум в двух российских точках (critical, 10m)

```promql
(sum by(job, instance, target) (tspu_block_suspected) >= 2)
and on(job, instance, target) (tspu_check_success == 1)
and on(job, instance, target)
  (time() - tspu_last_success_timestamp_seconds < 420)
```

Считаются точки, а не гарантированно независимые операторы.

### 3. Все наблюдаемые точки TLS недоступны (critical, 5m)

```promql
(max by(job, instance, target) (tspu_probe_tls_success) == 0)
and on(job, instance, target) (tspu_check_success == 1)
and on(job, instance, target)
  (time() - tspu_last_success_timestamp_seconds < 420)
```

### 4. Ошибка мониторинга или устаревшие данные (warning, 5m)

```promql
(tspu_check_success == 0)
or (time() - tspu_last_success_timestamp_seconds >= 420)
```

При старте timestamp равен нулю; pending period снижает вероятность стартового алерта.

### 5. Exporter недоступен (critical, 2m)

```promql
up{job="tspu-exporter"} == 0
```

Дополнительно можно отслеживать исчезновение всех scrape targets: `absent(up{job="tspu-exporter"})`.

### Вариант A: Grafana Managed Alerting → внешний Alertmanager

Для каждого условия создайте правило в Alerting → Alert rules, выберите Prometheus. Для Grafana удобнее использовать instant query A, которая всегда возвращает 0/1 для существующих series, и threshold `A > 0.5`. Например для первого алерта:

```promql
(tspu_block_suspected == bool 1)
* on(job, instance, target) group_left
  (tspu_check_success == bool 1)
* on(job, instance, target) group_left
  ((time() - tspu_last_success_timestamp_seconds) < bool 420)
```

Для остальных правил аналогично применяйте `bool` к сравнениям; в случае объединения ошибок используйте `clamp_max((tspu_check_success == bool 0) + ((time() - tspu_last_success_timestamp_seconds) >= bool 420), 1)`. Не используйте threshold `> 0` поверх фильтрующего выражения `up == 0`: оно возвращает ноль даже при аварии. Для него query — `up{job="tspu-exporter"} == bool 0`.

Evaluation interval: 30s или 1m; pending period — как указано выше. Добавьте labels `severity`, `service=tspu-exporter`. Настройте обработку No Data и Error отдельно от признаков блокировки; исчезновение метрик точек при ошибке адаптера не должно считаться подтверждённым восстановлением. Grafana может закрывать исчезнувшие series, поэтому получатель должен учитывать отдельный алерт о потере мониторинга.

Подключите внешний Alertmanager в настройках Grafana Alerting (названия меню зависят от версии). В конфигурации Alertmanager data source включите передачу Grafana-managed alerts, если этого требует версия Grafana; убедитесь, что внешний получатель активирован. Проверьте появление тестового алерта во внешнем Alertmanager.

### Вариант B: Prometheus → Alertmanager

Если Grafana нужна только для dashboard, можно использовать приложенный `monitoring/alert-rules.yml`. Он содержит правила блокировки, нескольких точек, отказа зарубежного TLS, ошибки пробы, ошибки API и недоступности exporter. Пример глобальной недоступности выше можно добавить отдельно.

Добавьте в существующий `prometheus.yml`:

```yaml
rule_files:
  - /etc/prometheus/rules/alert-rules.yml
alerting:
  alertmanagers:
    - static_configs:
        - targets: ['alertmanager:9093']
```

Смонтируйте файл правил по указанному пути, проверьте `promtool check rules monitoring/alert-rules.yml` и перезагрузите Prometheus. Не включайте одни и те же правила одновременно в Grafana и Prometheus — иначе возможны дубли уведомлений.

## Alertmanager и Telegram

1. Создайте бота через `@BotFather` и получите токен.
2. Начните диалог с ботом или добавьте его в нужную группу/канал с правом отправки сообщений.
3. Получите числовой chat ID из доверенного Telegram API/административного инструмента (не передавайте токен сторонним сервисам).
4. Поместите токен в защищённый файл вне репозитория и смонтируйте его в контейнер Alertmanager как `/run/secrets/telegram_bot_token` с правами чтения для процесса.
5. Замените `chat_id` в `monitoring/alertmanager.yml` и подключите конфигурацию к существующему Alertmanager.

Пример конфигурации из архива:

```yaml
route:
  receiver: telegram
  group_by: [alertname, target]
  group_wait: 30s
  group_interval: 5m
  repeat_interval: 4h
receivers:
  - name: telegram
    telegram_configs:
      - bot_token_file: /run/secrets/telegram_bot_token
        chat_id: -1001234567890
        send_resolved: true
        parse_mode: ''
```

Проверьте поддержку `telegram_configs` и `bot_token_file` вашей версией Alertmanager, выполните `amtool check-config monitoring/alertmanager.yml`. Если используется общий Alertmanager, добавьте отдельный receiver и дочерний маршрут по метке `service` или `alertname`, вместо замены всей маршрутизации.

`send_resolved: true` отправляет уведомление о закрытии алерта. Закрытие из-за исчезновения данных не равнозначно подтверждённому восстановлению. Пример желаемого сообщения (не встроенный шаблон):

```text
FIRING: TSPUBlockSuspected
Target: production
Probe: isp1
Severity: warning
TLS RU FAIL / FOREIGN OK
Possible regional filtering
```

## Локальное тестирование

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

Тесты используют сокращённые fixtures на основе двух предоставленных ответов: blocked (4 подозрения), clean (4 нуля), failed российской и зарубежной проб, отказ зарубежного TLS и mock POST. Они не обращаются к внешнему API.

## Ограничения

- Живой API, Docker, Grafana и Telegram не проверены. Согласуйте автоматические запросы и лимиты с владельцем сервиса.
- Последовательный опрос ограничивает параллелизм, но нет retry/backoff для HTTP 429; не увеличивайте частоту без согласования.
- Нет inventory ожидаемых точек, HTTP-проверки сайта и доказательства причин фильтрации. TLS успешен не обязательно для вашего домена: в примерах SNI yahoo.com.
- При пропадании данных alert может закрыться; это не подтверждение восстановления. Настройте отдельные уведомления ошибок мониторинга.
- Встроенной аутентификации /metrics нет. Не публикуйте endpoint в Интернет и не передавайте приватные IP третьей стороне.

## Дополнительные правила из monitoring/alert-rules.yml

| Alert | PromQL | Pending |
|---|---|---|
| TSPUProbeFailed | `tspu_probe_valid == 0` | 5m |
| TSPUForeignTLSFailed | `tspu_probe_tls_success{region="FOREIGN"} == 0` (с проверкой свежести в YAML) | 5m |

Для Grafana используйте булевы сравнения `== bool 0` и threshold > 0.5. Отказ зарубежной точки не означает глобальную недоступность.
