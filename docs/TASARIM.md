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
 olay, onay)   wake-up)         üretilen çıktılar)      Claude Agent SDK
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
| budget_tokens / used_tokens | int | |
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
- `artifacts` — üretilen dosyalar (Excel, SCL, XML, zip): `id, project_id, task_id, kind, path, created_at`
- `uploads` — kullanıcının yüklediği dosyalar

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
- Proje Müdürü bir görevin sonucuna göre **yeni görevler ekleyebilir** (ör. okuyucu eksik datasheet bulursa
  araştırma görevi). Döngüye girmeyi önlemek için proje başına görev sayısı ve derinlik sınırı vardır.

## 5. Ajan kartları ve kayıt sistemi

Her ajan `agents/cards/<id>.yaml` dosyasıdır (dosya adı = `id`). Backend açılışta kartları okur ve doğrular;
hatalı kartta **açılmaz** ve tüm hataları dosya + alan adıyla tek mesajda listeler (bilinmeyen alan da hatadır).
`app.agents.supervisor` her kart için `workers` adet worker süreci başlatır ve çökeni yeniden başlatır.
**Yeni ajan = yeni kart + prompt dosyası.**

`runtime` alanı görevi hangi executor'ın çalıştıracağını seçer: `fake` (bekler, sabit sonuç yazar; Sprint 1–2)
veya `claude` (Claude Agent SDK; Sprint 3). Seçim ajan id'sine göre değil yalnızca `runtime`'a göre yapılır.
`fake` kartları isteğe bağlı bir `fake:` bloğu taşır: `duration_seconds`, `result_summary`, `used_tokens`,
`outputs` (bölüm başına eklenecek veri), `fail_times` (testler için: ilk N denemede hata).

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
tools:                    # izin verilen MCP araçları
  - pricing_db.lookup
  - web.search
  - web.fetch
  - excel_writer.create_quote
approval_required_for:
  - quote.send            # teklif müşteriye gitmeden önce insan onayı
limits:
  max_tokens_per_task: 200000
  max_tool_calls: 60
workers: 1
```

### İlk ajan kadrosu

| id | Rol | Yetenekler | Okur | Yazar |
|---|---|---|---|---|
| `proje-muduru` | Prompt'u görevlere böler, sonuçları izler, kullanıcıya özet verir | `plan.decompose`, `plan.review` | tümü | görev panosu, `open_questions` |
| `proje-okuyucu` | EPLAN export'ları ve dokümanları okur | `project.read`, `io.extract`, `bom.extract` | uploads | `meta`, `process`, `io_list`, `devices`, `bom` |
| `arastirmaci` | Datasheet, standart, ürün alternatifi araştırır | `research.component`, `research.standard` | ilgili bölüm | notlar, `devices` zenginleştirme |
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
`generators/excel/` şablonlu çalışma kitabı üretir: `Malzeme` (BOM, fiyat kaynağı, tarih, durum),
`İşçilik` (mühendislik/pano/devreye alma saatleri), `Özet` (formüllü toplamlar, kur, marj).
Değerler formül olarak yazılır, sabit sayı olarak değil.

## 7. REST ve WebSocket

### 7.1 REST uç noktaları
| yöntem | yol | not |
|---|---|---|
| GET | `/health` | DB + Redis durumu |
| POST/GET | `/api/projects` | proje oluştur / listele |
| GET | `/api/projects/{id}` | |
| GET | `/api/projects/{id}/tasks` | `seq` sırasıyla |
| POST | `/api/projects/{id}/tasks` | `TaskSpec` listesi; geçersiz graf/yetenek → 422 |
| POST | `/api/projects/{id}/prompt` | prompt çubuğu. Sprint 2: sabit demo görev ağacı (`board/demo_plan.py`); Sprint 3: Proje Müdürü |
| GET | `/api/projects/{id}/events?after_id=&limit=&agent_id=&latest=` | `latest=true`: son `limit` olay |
| GET | `/api/tasks/{id}` | |
| GET | `/api/agents` | yüklü kartlar (ofis arayüzü için) |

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
| `artifact.created` | `artifact_id, kind, name` (Sprint 4) |
| `project.created` | `name, customer` |

Ajan çalıştırıcısı araç çağrılarını izleyip otomatik `agent.status.activity` üretir;
`agent.speech` için ajanın kısa bir "şu an ne yapıyorum" cümlesi yazmasını sağlayan hafif bir araç sunulur
(executor'a `TaskContext.say` olarak verilir; sahte ajanlar kartlarındaki `fake.speech` cümlelerini söyler).
Worker görev başlarken `working` (activity = görev başlığı), bitince `idle`, hata ile bitince `error` yayınlar.

## 8. Arayüz

- **Ofis sahnesi:** odalar (Yönetim, Mühendislik, Muhasebe/Satın Alma). Her ajan bir masada; durumuna göre
  animasyon/renk (boşta, düşünüyor, çalışıyor, onay bekliyor, hata). Ajana tıklayınca yan panelde:
  mevcut görevi, son olayları, kullandığı araçlar, ürettiği çıktılar.
- **Görev panosu:** kanban sütunları = görev durumları; bağımlılıklar oklarla ya da görev detayında.
- **Prompt çubuğu (altta, sabit):** metin + dosya yükleme; aktif proje seçili.
- **Onay kutusu:** bekleyen onaylar, sayaç rozeti; onayla/reddet/yorum.
- **Proje Dosyası görüntüleyici:** bölümler, revizyon geçmişi, kim yazdı.
- Arayüz dili Türkçe.
- **Durum modeli:** arayüzün proje durumu (görevler, ajan durumları, konuşmalar, olay günlüğü) tamamen WebSocket
  olaylarından kurulur (Zustand). Sayfa yenilenince geçmiş yeniden oynatılır, durum aynen geri gelir. Seçili proje
  adres çubuğunda (`?proje=<id>`) tutulur. Proje çok büyürse ileride anlık görüntü (snapshot) eklenebilir.
- Konuşma balonu yalnızca yeni olaylarda (son 7 sn) görünür; geçmiş yeniden oynatılırken eski balonlar açılmaz.

## 9. Güvenlik, maliyet, gözlemlenebilirlik

- Ajanlar yalnızca kartındaki araçları çağırabilir; dosya sistemi erişimi proje klasörüyle sınırlı.
- Görev başına token ve araç çağrısı sınırı; proje başına günlük maliyet sınırı. Kullanım `events`'e yazılır.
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
