# Dijital Otomasyon Ofisi — Tasarım Dokümanı

## 1. Amaç ve kapsam

Gelen bir otomasyon projesini (EPLAN export'ları, PDF'ler, kullanıcının yazdığı proses tarifi) okuyup:
- teknik araştırmayı yapan,
- malzeme listesini (BOM) çıkaran ve fiyatlandırıp taslak teklif Excel'i üreten,
- Siemens PLC yazılımını (LAD/SCL) ve WinCC Unified HMI ekranlarını tasarlayan

ajanlardan oluşan, web tabanlı bir dijital ofis. Kullanıcı ajanları bir ofis görünümünde izler,
alttaki prompt çubuğundan iş verir, gerektiğinde onay verir. Yeni ajanlar kartla eklenir.

**İlk sürümde kapsam dışı:** çok kiracılı (multi-tenant) yapı, faturalama, Siemens dışı PLC markaları,
PLC'ye canlı yükleme (download). PLC'ye yükleme her zaman insan tarafından yapılır.

## 2. Mimari

```
┌──────────────────────── Tarayıcı (React) ────────────────────────┐
│  Ofis sahnesi │ Görev panosu (kanban) │ Onay kutusu │ Prompt çubuğu │
└───────────────┬──────────────────────────────────────────────────┘
                │ REST + WebSocket
┌───────────────▼──────────────── Backend (FastAPI) ───────────────┐
│ API  │ Board servisi │ Proje Dosyası servisi │ Olay yayıncısı      │
└──┬───────────┬───────────────────┬───────────────────────┬───────┘
   │           │                   │                       │
PostgreSQL   Redis pub/sub     Dosya deposu            Ajan çalıştırıcıları (worker)
(görev, proje, (olaylar,       (yüklenen dosyalar,     her ajan kartı için 1..N worker,
 olay, onay)   wake-up)         üretilen çıktılar)      Claude (Messages API, §5.1)
                                                           │
                                                     MCP araç sunucuları
                         eplan_reader │ web arama │ pricing_db │ excel_writer │ tia_bridge (Windows)
```

- **Board servisi:** görev oluşturma, bağımlılık çözme (`pending -> ready`), atomik üstlenme, lease, yeniden deneme.
- **Ajan worker'ları:** ayrı süreçler. Board'u Redis'ten gelen "yeni hazır görev" sinyaliyle ya da kısa aralıklı
  yoklamayla dinler; kartındaki yeteneklere uyan görevi üstlenir, çalıştırır, sonucu yazar.
- **Olay yayıncısı:** her durum değişikliği, değişikliği yapan transaction içinde `events` tablosuna yazılır;
  transaction **commit olduktan sonra** (SQLAlchemy `after_commit`) Redis'te `ofis:project:{id}:events` kanalına
  yayınlanır. Geri alınan işlemin olayı hiç yayınlanmaz. Yayın "en iyi çaba"dır: doğruluğun kaynağı Postgres'tir,
  istemciler (yeniden) bağlanınca eksikleri oradan alır. Ofis arayüzü yalnızca bu olaylardan beslenir.

## 3. Veri modeli

### 3.1 Project
| alan | tip | not |
|---|---|---|
| id | uuid | |
| name | text | |
| customer | text | |
| status | enum | `active`, `archived` |
| created_at | timestamptz | |

### 3.2 ProjectFile (Proje Dosyası)
Projenin tek doğru kaynağı. Bölümlere ayrılmış JSON; her bölüm Pydantic şemasıyla doğrulanır ve
**versiyonlanır** (her yazma yeni bir revizyon, `section`, `revision`, `written_by_task`, `data`).

Bölümler:
- `meta` — proje bilgileri, müşteri, standartlar, PLC/HMI tercihleri (ör. S7-1500, TIA V20, WinCC Unified)
- `process` — proses tarifi, istasyonlar, sıralı adımlar, çalışma modları (otomatik/manuel/bakım)
- `io_list` — I/O listesi
- `devices` — motorlar, valfler, sensörler, sürücüler
- `bom` — malzeme listesi ve fiyatlar
- `plc_ir` — PLC programının ara formatı
- `hmi_ir` — HMI ekranlarının ara formatı
- `quote` — teklif özeti (malzeme, işçilik, mühendislik, marj, kur)
- `open_questions` — ajanların kullanıcıya sorduğu, cevap bekleyen sorular
- `notes` — araştırma notları ve kaynaklar (ör. `arastirmaci` çıktıları)

Tablo: `project_file_revisions(id, project_id, section, revision, written_by_task, written_by_agent, data, created_at)`,
`(project_id, section, revision)` tekil. Aynı bölüme eşzamanlı yazanlar `pg_advisory_xact_lock` ile sıralanır;
revizyon numaraları boşluksuz artar. Görev yalnızca kendi `output_sections` listesindeki bölümlere yazabilir;
başka bölüme yazmaya çalışan görev `failed` olur.

Örnek `io_list` öğesi:
```json
{
  "tag": "M01_RUN_FB",
  "address": "%I0.0",
  "type": "DI",
  "device": "M01",
  "description": "Konveyör motoru çalışıyor geri bildirimi",
  "source": "eplan:PLC_assignment_list.xml#row42",
  "safety_related": false
}
```

Örnek `bom` öğesi:
```json
{
  "item_no": 12,
  "order_number": "6ES7512-1DK01-0AB0",
  "manufacturer": "Siemens",
  "description": "CPU 1512SP-1 PN",
  "qty": 1,
  "unit": "adet",
  "unit_price": 1250.00,
  "currency": "EUR",
  "price_source": "pricing_db:distributor_list_2026Q4",
  "price_date": "2026-11-30",
  "price_status": "verified",
  "source": "eplan:parts_list.xml#line12"
}
```
`price_status`: `verified` (kendi veritabanı/distribütör listesi), `web_estimate` (web'den tahmin), `missing`.

### 3.3 Task
| alan | tip | not |
|---|---|---|
| id | uuid | |
| seq | bigint | monoton oluşturma sırası; aynı transaction'da oluşan görevlerin kararlı sıralaması |
| project_id | uuid | |
| parent_id | uuid? | Proje Müdürü'nün böldüğü üst görev |
| title | text | Türkçe, arayüzde görünür |
| capability | text | gerekli yetenek, ör. `bom.extract`, `pricing.quote`, `plc.generate` |
| input | jsonb | parametreler + okunacak Proje Dosyası bölümleri |
| output_sections | text[] | yazacağı bölümler |
| depends_on | uuid[] | GIN indeksli (`@>` ile bağımlılar bulunur) |
| status | enum | aşağıda |
| priority | int | büyük olan önce üstlenilir; eşitse `seq` sırası (FIFO) |
| assigned_agent | text? | ajan kart id'si |
| worker_id | text? | |
| lease_expires_at | timestamptz? | |
| attempts / max_attempts | int | varsayılan max 3 |
| budget_tokens / used_tokens | int | tüm denemelerin toplamı; aşılırsa görev `failed` |
| cost_usd | numeric(12,6) | tüm denemelerin LLM maliyeti (liste fiyatı, tahmini) |
| result_summary | text? | arayüzde gösterilen kısa özet |
| error | text? | |
| requires_approval | bool | |
| created_at / updated_at / started_at / finished_at | timestamptz | `started_at`, `finished_at` DB saati (`clock_timestamp()`) |

Enum'lar PostgreSQL native enum değil, `VARCHAR + CHECK` olarak tutulur (migration'lar sade kalsın).

### 3.4 Diğer tablolar
- `events` — `id bigint identity, project_id, task_id?, agent_id?, type, payload jsonb, created_at` (yalnız ekleme).
  Olay, anlattığı durum değişikliğiyle **aynı transaction'da** yazılır; `id` sırası olay sırasıdır
  (`GET /api/projects/{id}/events?after_id=` ile kaldığı yerden okunur).
- `approvals` — `id, task_id, question, options jsonb, decision?, comment?, decided_by?, decided_at?`
- `uploads` — kullanıcının yüklediği dosyalar: `id, project_id, filename, path, size, content_type, sha256,
  created_at`. Dosya `STORAGE_DIR/projects/<proje>/uploads/<id>/<dosya adı>` altında durur (disk adı = görünen
  ad, böylece okuyucuların `dosya#satır` kaynak referansları kullanıcının gördüğü adla eşleşir). En fazla 50 MB;
  `path` her zaman `STORAGE_DIR`'e göreli ve dışına çıkamaz. Her yükleme bir `upload.created` olayıdır.
- `artifacts` — ajanların ürettiği dosyalar (Excel, SCL, XML, zip): `id, project_id, task_id, agent_id, kind,
  filename, path, size, created_at`. Ajan dosyayı çalışırken `projects/<proje>/artifacts/` altına yazar ve
  **sahneler**; kaydı ve `artifact.created` olayını board, görevi tamamlarken aynı transaction'da yazar
  (görev düşerse kayıt oluşmaz).
- `price_entries` — kendi fiyat listemiz: `order_key` (normalize sipariş no), `order_number, manufacturer,
  description, unit_price, currency, source, price_date`. Kaynağı, para birimi veya tarihi olmayan satır içe
  aktarılmaz (CLAUDE.md kural 5). Aynı ürünün birden çok kaydı tutulur; arama en yeni `price_date`'i döner.

## 4. Görev yaşam döngüsü

```
pending ──(tüm depends_on = done)──► ready ──(claim)──► claimed ──► running ──► done
                                       ▲                              │  │
                                       └──── lease doldu / hata ──────┘  └──► waiting_approval ──(onay)──► done
                                             (attempts < max)                         └──(red)──► failed / yeniden
                                                       └─ attempts = max ──► failed
```

**Üstlenme (claim), atomik:**
```sql
SELECT id FROM tasks
WHERE status = 'ready' AND capability = ANY(:agent_capabilities)
ORDER BY priority DESC, created_at
FOR UPDATE SKIP LOCKED
LIMIT 1;
-- aynı transaction içinde: status='claimed', assigned_agent, worker_id, lease_expires_at = now() + lease
```
- `attempts` üstlenme anında artar. Worker çalışırken lease'i heartbeat ile uzatır (lease/3 aralıkla);
  heartbeat `false` dönerse lease kaybedilmiştir, worker işi bırakır ve sonucu board tarafından reddedilir
  (`complete`/`fail` yalnızca görevi elinde tutan `worker_id` için çalışır).
- Lease dolan görevleri geri alma (`reclaim_expired`) şimdilik **her worker'ın her üstlenme denemesinden önce**
  çalışır (`SKIP LOCKED` ile, ayrı bir süreç gerekmez). `attempts < max_attempts` ise `ready`, değilse `failed`.
- Hata: executor hatası `attempts < max_attempts` ise görevi `ready`'e döndürür; `retryable=False` hatalar ve
  bütçe aşımı doğrudan `failed` olur.
- Bir görev `done` olunca, ona bağımlı görevler kontrol edilir ve koşulu sağlayanlar `ready` yapılır;
  Redis'e `task.ready` sinyali atılır. (Sprint 1: worker'lar kısa aralıklı yoklama yapar; Redis sinyali Sprint 2'de.)
- Görevler toplu oluşturulur (`TaskSpec` listesi). Toplu içinde birbirine `key` ile, mevcut görevlere id ile
  bağlanılır. Oluşturma tek transaction'dır: döngü, kendine bağımlılık, bilinmeyen/başka projedeki bağımlılık,
  başarısız göreve bağımlılık veya hiçbir kartta olmayan yetenek varsa **hiçbiri** oluşturulmaz.
- Başarısız bir görevin bağımlıları `pending` kalır (Sprint 5: kullanıcıya gösterme / yeniden deneme).
- **Plan = alt görevler.** Prompt çubuğu tek bir planlama görevi açar (`plan.decompose`, girdi:
  `prompt`, `uploads`, `expects_plan: true`). Bu yeteneğe sahip ajan (Proje Müdürü) planını `propose_plan`
  aracıyla önerir; plan, görev `complete` edilirken **aynı transaction'da** bu görevin alt görevleri
  (`parent_id`) olarak panoya eklenir. Plan iki kez kontrol edilir: araçta (model hatayı görüp düzeltsin diye)
  ve board'da (son bekçi). Kurallar (`board/plan.py`): her görevin plan içinde benzersiz `key`'i var,
  bağımlılıklar yalnızca aynı plandaki key'ler, döngü yok, yetenekler ofiste mevcut; sınırlar
  `MAX_TASKS_PER_PLAN` (25), `MAX_TASKS_PER_PROJECT` (200), `MAX_TASK_DEPTH` (3; kök görev = 1).
  Reddedilen planın hiçbir parçası yazılmaz, görev `failed` olur.
- Bir kartın `approval_required_for` listesindeki yeteneğe sahip plan görevi her zaman `requires_approval`
  alır (kural 2).
- Görev sonucu da doğrulanır: yazılan her Proje Dosyası bölümü şemasına uymalı (`schemas/project_file.py`),
  aksi halde görev `failed` olur ve hiçbir bölüm yazılmaz.

## 5. Ajan kartları ve kayıt sistemi

Her ajan `agents/cards/<id>.yaml` dosyasıdır (dosya adı = `id`). Backend açılışta kartları okur ve doğrular;
hatalı kartta **açılmaz** ve tüm hataları dosya + alan adıyla tek mesajda listeler (bilinmeyen alan da hatadır).
`app.agents.supervisor` her kart için `workers` adet worker süreci başlatır ve çökeni yeniden başlatır.
**Yeni ajan = yeni kart + prompt dosyası.**

`runtime` alanı görevi hangi executor'ın çalıştıracağını seçer: `fake` (bekler, sabit sonuç yazar)
veya `claude` (§5.1). Seçim ajan id'sine göre değil yalnızca `runtime`'a göre yapılır.
`fake:` bloğu: `duration_seconds`, `result_summary`, `used_tokens`, `outputs` (bölüm başına eklenecek veri),
`speech`, `new_tasks` (planı isteyen görevde eklenecek alt görevler), `fail_times` (testler: ilk N denemede hata).
`claude` kartları da `fake:` bloğu taşıyabilir: `LLM_MODE=fake` iken model yerine o çalışır (anahtarsız
geliştirme, tarayıcı testleri). `used_tokens` verilmişse sahte çalışma da `simulated: true` işaretli bir
`llm.call` olayı yazar, böylece maliyet göstergesi anahtarsız da denenebilir.

```yaml
id: fiyatlandirma
name: "Ayşe — Fiyatlandırma"
room: muhasebe            # ofiste oturduğu oda
avatar: accountant_1
runtime: claude            # claude | fake
model: claude-sonnet-5-5
system_prompt: prompts/fiyatlandirma.md   # agents/ klasörüne göre; dosya yoksa kart reddedilir
capabilities:
  - pricing.quote
reads: [meta, bom]
writes: [bom, quote]
tools:                    # izin verilen araçlar (claude kartında bilinmeyen araç = kart reddedilir)
  - project_file.read
  - project_file.write
  - say
  # Sprint 4+: pricing_db.lookup, web.search, excel_writer.create_quote (MCP)
approval_required_for:
  - quote.send            # teklif müşteriye gitmeden önce insan onayı
limits:
  max_tokens_per_task: 200000
  max_tool_calls: 60
workers: 1
```

### 5.1 `claude` çalışma ortamı

**Karar (Sprint 3):** planlanan Claude Agent SDK yerine Anthropic Python SDK'sı (Messages API) ve **kendi araç
döngümüz** kullanılır (`agents/claude_executor.py`). Gerekçe: (1) model yalnızca kartın araçlarını görür;
Agent SDK'nın yerleşik dosya/bash araçlarına ihtiyaç yok, kapatmakla uğraşmak yerine hiç olmamaları daha güvenli;
(2) her çağrının token ve maliyeti ayrı ayrı sayılır, bütçe çağrı arasında kesilebilir; (3) testlerde
`LLMClient` protokolü sahte istemciyle (`ScriptedLLMClient`) değiştirilir; (4) Proje Dosyası ve plan
değişiklikleri çalışma sırasında **sahnelenir**, görev bitince board tek transaction'da yazar.

**Karar (Sprint 4): MCP sunucuları + süreç içi araçlar.** `mcp_servers/eplan_reader` ve `mcp_servers/pricing_db`
gerçek MCP sunucularıdır (stdio; ofis dışındaki MCP istemcileri için). Ofisin içinde aynı fonksiyonlar
**süreç içinde** çağrılır (`agents/office_tools.py`): görev başına alt süreç açılmaz, dosya erişimi görevin
kendi projesinin yüklemeleriyle sınırlanır (araç şemasında `enum`), testler ek altyapı istemez. Mantık tek
yerde (`mcp_servers/` paketleri) olduğu için iki yol ayrışmaz. Web arama ve sayfa okuma Anthropic'in **sunucu
araçlarıdır** (`web_search_20260318`, `web_fetch_20260318`); yerel kod çalışmaz.

- **Kart → çalıştırma:** sistem prompt'u = kartın `system_prompt` dosyası (görevden göreve değişmez, önbelleğe
  alınır); görev bilgisi ilk kullanıcı mesajında JSON olarak (başlık, yetenek, girdi, okunur/yazılır bölümler,
  plan görevinde ofisteki yetenekler). Model: kartın `model`'i, yoksa `DEFAULT_MODEL` (`claude-opus-5-5`).
  Çağrı: düşünme `adaptive`, `output_config.effort` = `LLM_EFFORT`, `max_tokens` 16000, otomatik önbellek
  (`cache_control`), zorunlu `tool_choice` yok (bu modelde 400 döner; `auto` + `strict` şemalar).
- **Ret (refusal) yedeği:** her istek `server-side-fallback-2026-07-01` betası ve `fallbacks: "default"` ile
  gider; güvenlik sınıflandırıcısı reddederse API isteği aynı çağrıda önerilen modelle tekrar çalıştırır.
  Yanıttaki `fallback` blokları ve düşünme blokları sonraki isteklere aynen geri gönderilir. Maliyet
  `usage.iterations` üzerinden her denemenin kendi modelinin fiyatıyla hesaplanır. Zincirin tamamı reddederse
  (`stop_reason: refusal`) görev yeniden denenmeden `failed` olur.
- **Yerleşik araçlar** (`agents/tools.py`; API adı noktasız: `project_file__read`):

  | kart adı | ne yapar | ne zaman sunulur |
  |---|---|---|
  | `project_file.read` | bölümün son revizyonu (bu görevde sahnelenmiş hâli önceliklidir) | kart `reads` boş değilse; yalnız o bölümler |
  | `project_file.write` | bölümü baştan yazar; şemaya göre doğrular, hata modele `is_error` olarak döner | `writes` ∩ görevin `output_sections` boş değilse |
  | `say` | `agent.speech` olayı (konuşma balonu) | kartta varsa |
  | `task_board.propose_plan` | planı doğrular ve sahneler; hata mesajı geçerli yetenekleri listeler | kartta varsa ve görev `expects_plan` ise |
  | `eplan_reader.inspect_file` / `.read_parts_list` / `.read_plc_assignment` | yüklenen dosyayı okur (XML/CSV/XLSX; DE/EN/TR sütun adları); BOM satırları sipariş no'ya göre toplanır, adresler IEC'ye çevrilir, her satır `dosya#satır` kaynağı taşır | kartta varsa ve projede yükleme varsa |
  | `pricing_db.lookup` | sipariş no listesi → fiyat, para birimi, `price_source`, `price_date`, `price_status: verified` | kartta varsa |
  | `excel_writer.create_quote` | bu görevde sahnelenmiş (yoksa kayıtlı) `bom` + `quote` + `meta` → formüllü Excel, artifact olarak sahnelenir | kartta varsa |
  | `web.search` / `web.fetch` | sunucu araçları (en fazla 8 arama / 12 sayfa okuma); `pause_turn` gelirse asistan turu aynen geri gönderilir (en fazla 5 kez), `container` kimliği sonraki isteklere taşınır | kartta varsa |

  Her araç çağrısı otomatik bir `agent.status` (`working`, `activity` = "Proje Dosyası okunuyor: bom" gibi)
  yayınlar. Model bilinmeyen/izinsiz bir araç ya da bölüm isterse hata mesajı alır, görev düşmez.
- **Sınırlar:** token sınırı = min(kartın `limits.max_tokens_per_task`, görev bütçesi − önceki denemeler);
  her çağrıdan sonra kontrol edilir, aşılırsa görev yeniden denenmeden `failed`. `limits.max_tool_calls`
  aşılırsa da `failed`. Model görevi bitirmeden durursa (plan önerilmedi, zorunlu bölüm yazılmadı) en fazla
  2 kez hatırlatılır; `input.optional_sections` içindeki bölümler zorunlu değildir.
- **Hatalar:** ağ/aşırı yük/429 → yeniden denenebilir (`attempts` kadar); 4xx, kimlik bilgisi yok, refusal,
  bütçe → kalıcı hata. Kimlik bilgisi: `.env` içinde `ANTHROPIC_API_KEY` (ya da `ant auth login`);
  yoksa `LLM_MODE=fake`.
- **Maliyet:** fiyat tablosu `llm/pricing.py` (USD / milyon token, liste fiyatı; bilinmeyen model varsayılan
  modelin fiyatıyla ve `price_estimated: true`); web arama ayrıca arama başına $0,01. Her çağrı bir `llm.call`
  olayıdır; görev bitince/düşünce token ve maliyet görevin `used_tokens` / `cost_usd` alanlarına eklenir.
- **Görev özeti:** ilk kullanıcı mesajı ayrıca `bugun` (fiyat tarihi için) ve projede yükleme varsa
  `yuklenen_dosyalar` içerir. Sistem prompt'u görevden göreve aynı kalır (önbellek).
- **Sahte mod (`LLM_MODE=fake`):** kartın `fake` bloğu şemaya uygun örnek bölümler yazar; `fake.tool_calls`
  ile kartın araçları da gerçekten çalıştırılabilir (ör. `fiyatlandirma` sahte modda da gerçek Excel üretir).

### İlk ajan kadrosu

| id | Rol | Yetenekler | Okur | Yazar |
|---|---|---|---|---|
| `proje-muduru` | Prompt'u görevlere böler, sonuçları izler, kullanıcıya özet verir | `plan.decompose`, `plan.review` | tümü | görev panosu, `open_questions` |
| `proje-okuyucu` | EPLAN export'ları ve dokümanları okur | `project.read`, `io.extract`, `bom.extract` | uploads, tümü | `meta`, `process`, `io_list`, `devices`, `bom`, `open_questions` |
| `arastirmaci` | Datasheet, standart, ürün alternatifi araştırır (web, kaynak URL'siyle) | `research.component`, `research.standard` | tümü | `notes`, `devices` zenginleştirme |
| `fiyatlandirma` | BOM fiyatlandırır, teklif Excel'i üretir | `pricing.quote` | `bom`, `meta` | `bom`, `quote`, artifact |
| `plc-yazilim` | PLC IR üretir, generator'ı çağırır, derleme hatalarını düzeltir | `plc.design`, `plc.generate` | `process`, `io_list`, `devices` | `plc_ir`, artifact |
| `hmi-tasarim` | Ekran yapısı, tag bağlama, alarm listesi | `hmi.design` | `plc_ir`, `io_list` | `hmi_ir`, artifact |

Tipik akış: kullanıcı EPLAN export'larını yükler + "teklif ve PLC yazılımı" der →
`proje-muduru` şu görevleri oluşturur: `project.read` → (`bom.extract` → `pricing.quote`) ve
(`io.extract` → `plc.design` → `plc.generate` → `hmi.design`). Dallar paralel ilerler.

## 6. Ara formatlar (IR) ve generator'lar

### PLC IR (özet)
```json
{
  "target": {"cpu": "S7-1500", "tia_version": "V20"},
  "library_blocks": ["FB_Motor", "FB_Valve", "FB_AnalogScale", "FB_Alarm"],
  "blocks": [
    {
      "name": "FC_Conveyor",
      "type": "FC",
      "language": "LAD",
      "networks": [
        {
          "title": "Konveyör start/stop mührü",
          "logic": {"coil": "Q_M01_RUN", "set": {"and": ["I_START", {"not": "I_STOP"}, "SAFETY_OK"]}, "seal": true}
        }
      ]
    }
  ],
  "instances": [{"block": "FB_Motor", "name": "M01", "params": {"Run_FB": "M01_RUN_FB"}}],
  "safety_flags": ["SAFETY_OK kaynağı F-CPU'dan gelmeli — insan onayı gerekli"]
}
```
- Ajan sıfırdan blok yazmak yerine önce **kendi standart kütüphanemizdeki blokları** (`library_blocks`) kullanır.
- `generators/plc/` IR'yi doğrular, sonra SCL kaynak dosyasına (ilk hedef) ve SimaticML/SIMATIC SD
  LAD formatına (ikinci hedef) çevirir. Altın çıktı testleriyle korunur.
- TIA köprüsü geldiğinde: içe aktar → derle → hata listesini `plc-yazilim` ajanına geri ver → düzelt (en fazla N tur).

### HMI IR (özet)
Ekran listesi, şablon (header/navigasyon), her ekrandaki nesneler (motor faceplate, valf, trend, alarm görünümü)
ve tag bağlantıları. `generators/hmi/` bunu WinCC Unified içe aktarma formatına çevirir (köprü fazında).

### Teklif Excel'i
`generators/excel/quote.py` (`build_quote_workbook` / `write_quote`) dört sayfa üretir:
- `Parametreler`: teklif para birimi, kur tablosu (`quote.exchange_rates`), marj %, geçerlilik.
- `Malzeme`: BOM satırları; birim fiyat ve para birimi girdi, `Kur` = `VLOOKUP` (Parametreler), teklif para
  birimindeki birim fiyat ve satır toplamı formül; fiyat kaynağı, tarihi ve `Durum`
  (Doğrulandı / Doğrulanmadı = web tahmini / Fiyat yok; renkli). Toplam `=SUM(...)`.
- `İşçilik`: kalem, saat, saat ücreti (`labor_rates`, `"*"` = varsayılan), tutar formülü.
- `Özet`: malzeme, işçilik, ara toplam, marj, genel toplam (hepsi formül) ve kontrol sayaçları
  (`COUNTIF` ile doğrulanmamış / fiyatsız / kuru eksik satır sayısı).
Değerler formül olarak yazılır, sabit sayı olarak değil. Altın çıktı: `tests/golden/excel/quote_basic.json`;
formüllerin gerçekten hesaplandığı LibreOffice ile test edilir (`soffice` yoksa test atlanır).

### BOM doğrulama (Sprint 4)
`mcp_servers/eplan_reader/compare.py`: ofisin okuduğu BOM'u elle hazırlanmış BOM ile kalem bazında karşılaştırır
(sipariş no anahtarı; yoksa açıklama). Her elle satırı `match` / `qty_diff` / `missing`, yalnız bizde olan
`extra`; rapor: birebir eşleşme oranı ve bulunma oranı. Proje klasörü = parça listesi export'ları + `elle_bom.*`.

## 7. REST ve WebSocket

### 7.1 REST uç noktaları
| yöntem | yol | not |
|---|---|---|
| GET | `/health` | DB + Redis durumu |
| POST/GET | `/api/projects` | proje oluştur / listele |
| GET | `/api/projects/{id}` | |
| GET | `/api/projects/{id}/tasks` | `seq` sırasıyla |
| POST | `/api/projects/{id}/tasks` | `TaskSpec` listesi; geçersiz graf/yetenek → 422 |
| POST | `/api/projects/{id}/prompt` | prompt çubuğu: `{text, uploads[]}` → tek planlama görevi (`PROMPT_CAPABILITY`, varsayılan `plan.decompose`); bu yetenekte ajan yoksa 422 |
| GET | `/api/projects/{id}/events?after_id=&limit=&agent_id=&latest=` | `latest=true`: son `limit` olay |
| GET | `/api/tasks/{id}` | |
| GET | `/api/agents` | yüklü kartlar (ofis arayüzü için) |
| POST/GET | `/api/projects/{id}/uploads` | çok parçalı `files` (en fazla 50 MB/dosya) / liste. Prompt'ta `uploads` verilmezse projenin tüm yüklemeleri planlama görevine girer |
| GET | `/api/uploads/{id}/download`, `/api/artifacts/{id}/download` | dosya indirme |
| GET | `/api/projects/{id}/artifacts` | ajan çıktıları |
| GET | `/api/projects/{id}/project-file` | her bölümün son revizyonu (yazan ajan/görev) |
| GET | `/api/projects/{id}/project-file/{section}` | bölümün revizyon geçmişi (yeniden eskiye) |
| POST | `/api/projects/{id}/open-questions/{qid}/answer` | `{answer, answered_by?}` → `open_questions` bölümüne yeni revizyon (yazan: kullanıcı) |
| POST | `/api/prices/import` | çok parçalı `file` (CSV/XLSX) + `source`; tanınmayan dosya → 422 |
| GET | `/api/prices/stats` | kayıt sayısı, en yeni fiyat tarihi |

### 7.2 WebSocket olayları

Kanal: `/ws/projects/{project_id}?after_id=N`. Mesaj şekli:
`{ "id", "type", "ts", "project_id", "task_id", "agent_id", "data": {...} }` (`id` = `events.id`).

Bağlantı protokolü: sunucu önce Redis kanalına abone olur, sonra `id > after_id` olan tüm olayları Postgres'ten
gönderir (geçmiş), ardından `{"type": "replay.done"}` gönderir ve canlı akışa geçer. İki yoldan gelen aynı olay
bir kez gönderilir. Bilinmeyen proje → kapanış kodu `4404`.
Olaylar commit sırasına göre yayınlandığı için `id` sırası ile varış sırası nadiren farklı olabilir: istemci gördüğü
id'leri tutar, yeniden bağlanırken `after_id = max_görülen - 200` ister ve tekrarları atar; bir görevi/ajanı
kendi son uyguladığı olaydan daha eski bir olayla geri götürmez.

| type | data |
|---|---|
| `agent.status` | `agent_id, status: idle/thinking/working/waiting/error, task_id?, activity` (ör. "parts_list.xml okunuyor") |
| `agent.speech` | `agent_id, text` — ofiste konuşma balonu olarak görünür (kısa) |
| `task.created` / `task.updated` | görev özeti: panoyu yalnızca olaylardan kurmaya yeter (`task.updated` ayrıca `from_status`, varsa `reason`) |
| `approval.requested` / `approval.resolved` | onay nesnesi |
| `project_file.updated` | `section, revision, task_id` |
| `artifact.created` | `artifact_id, kind, name, size` |
| `upload.created` | `upload_id, filename, size` |
| `project.created` | `name, customer` |
| `llm.call` | `agent_id, model(s), stop_reason, fallback_used, tools[], input/output/cache token'ları, total_tokens, cost_usd, price_estimated, task_used_tokens, task_cost_usd, web_search_requests, web_fetch_requests` (+ `simulated` sahte modda) |

Ajan çalıştırıcısı araç çağrılarını izleyip otomatik `agent.status.activity` üretir;
`agent.speech` için ajanın kısa bir "şu an ne yapıyorum" cümlesi yazmasını sağlayan hafif bir araç sunulur
(executor'a `TaskContext.say` olarak verilir; sahte ajanlar kartlarındaki `fake.speech` cümlelerini söyler).
Worker görev başlarken `working` (activity = görev başlığı), bitince `idle`, hata ile bitince `error` yayınlar.

## 8. Arayüz

- **Ofis sahnesi:** odalar (Yönetim, Mühendislik, Muhasebe/Satın Alma). Her ajan bir masada; durumuna göre
  animasyon/renk (boşta, düşünüyor, çalışıyor, onay bekliyor, hata). Ajana tıklayınca yan panelde:
  mevcut görevi, son olayları, kullandığı araçlar, ürettiği çıktılar.
- **Görev panosu:** kanban sütunları = görev durumları; bağımlılıklar oklarla ya da görev detayında.
- **Prompt çubuğu (altta, sabit):** metin + dosya ekleme (📎); dosyalar prompt'tan önce yüklenir; aktif proje seçili.
- **Proje paneli (Sprint 4):** çıktılar (Excel indirme), yüklenen dosyalar, fiyat listesi içe aktarma, açık
  sorular (satır içi cevaplama) ve Proje Dosyası bölümleri (revizyon, yazan, JSON görünümü). `upload.created`,
  `artifact.created`, `project_file.updated` olayları gelince panel yeniden yüklenir.
- **Onay kutusu:** bekleyen onaylar, sayaç rozeti; onayla/reddet/yorum.
- **Proje Dosyası görüntüleyici:** bölümler, revizyon geçmişi, kim yazdı.
- Arayüz dili Türkçe.
- **Durum modeli:** arayüzün proje durumu (görevler, ajan durumları, konuşmalar, olay günlüğü) tamamen WebSocket
  olaylarından kurulur (Zustand). Sayfa yenilenince geçmiş yeniden oynatılır, durum aynen geri gelir. Seçili proje
  adres çubuğunda (`?proje=<id>`) tutulur. Proje çok büyürse ileride anlık görüntü (snapshot) eklenebilir.
- Konuşma balonu yalnızca yeni olaylarda (son 7 sn) görünür; geçmiş yeniden oynatılırken eski balonlar açılmaz.

## 9. Güvenlik, maliyet, gözlemlenebilirlik

- Ajanlar yalnızca kartındaki araçları çağırabilir; dosya sistemi erişimi proje klasörüyle sınırlı.
- Görev başına token ve araç çağrısı sınırı (§5.1); her LLM çağrısı `llm.call` olayı olarak yazılır, görev
  satırında toplam token ve `cost_usd` tutulur. Arayüz: başlıkta proje toplamı, görev kartında görev maliyeti
  (çalışan denemenin canlı harcaması dahil), ajan panelinde ajanın harcaması. Proje başına günlük maliyet
  sınırı: Sprint 5.
- Onay kapıları: güvenlik fonksiyonları, teklifin müşteriye gönderilmesi, mevcut kullanıcı dosyasının üzerine yazma.
- Her LLM çağrısının prompt/yanıt özeti ve araç çağrıları denetim için saklanır.

## 10. Bilinen riskler

| Risk | Önlem |
|---|---|
| LLM'in ürettiği PLC mantığı derlenir ama yanlış çalışır | IR doğrulama, kütüphane blokları, PLCSIM testleri, insan incelemesi |
| Web fiyatları güvenilmez | Önce kendi fiyat DB'si; `price_status` ile işaretleme |
| EPLAN PDF'leri okunamaz/eksik | XML export'u tercih; PDF yalnızca yedek yol, `open_questions`'a soru düşer |
| Ajanlar sonsuz görev üretir | Görev sayısı/derinlik sınırı, Proje Müdürü onayı |
| TIA Openness yalnızca Windows'ta ve lisanslı çalışır | Köprü ayrı bir servis; çekirdek sistem onsuz çalışır |
