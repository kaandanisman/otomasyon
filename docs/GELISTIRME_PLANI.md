# Geliştirme Planı

Her sprint sonunda sistem çalışır durumda olmalı. Bir sprint, "Bitti sayılır" maddelerinin hepsi
doğrulanmadan kapanmaz. Tamamlanan maddeleri `[x]` ile işaretle.

Öncelik sırası bilinçli: önce LLM'siz iskelet (görev panosu doğru çalışsın), sonra canlı ofis arayüzü,
sonra gerçek ajanlar. En hızlı iş değeri veren modül BOM + fiyatlandırma olduğu için PLC'den önce gelir.

---

## Sprint 0 — Depo ve iskelet
- [x] Klasör yapısı (`CLAUDE.md`'deki gibi), `.gitignore`, `.env.example`
- [x] `docker-compose.yml`: PostgreSQL 16, Redis
- [x] Backend: FastAPI, `/health`, SQLAlchemy + Alembic ilk migration, ruff + mypy + pytest ayarlı
- [x] Frontend: Vite + React + TS + Tailwind, boş ofis sayfası
- [x] `CLAUDE.md` içindeki komutlar gerçek komutlarla güncellendi

**Bitti sayılır:** `docker compose up -d`, backend ve frontend tek komutlarla açılıyor; `pytest` yeşil. ✅ (2026-12-13)

## Sprint 1 — Görev panosu ve ajan kayıt sistemi (LLM yok)
- [x] Modeller: Project, Task, Event, Approval, ProjectFile revizyonları
- [x] Board servisi: görev oluşturma, `depends_on` çözme, atomik claim (`FOR UPDATE SKIP LOCKED`), lease + heartbeat,
      lease dolunca geri alma, `max_attempts`
- [x] Ajan kartı YAML şeması + yükleyici + doğrulama (hatalı kart açılışta net hata verir)
- [x] Worker süreci: kartı alır, uygun görevi üstlenir, çalıştırır. Bu sprintte **sahte ajanlar** (bekleyip
      sabit sonuç yazan) kullanılır
- [x] REST: proje oluştur, görev listesi, görev detayı; olaylar `events` tablosuna yazılıyor

**Bitti sayılır:**
- [x] 3 sahte ajan, 10 görevlik bağımlılık ağacını doğru sırayla ve paralel dallarla bitiriyor (entegrasyon testi).
- [x] Aynı görevi iki worker asla birlikte üstlenmiyor (eşzamanlılık testi, 20 worker).
- [x] Worker'ı öldürünce görev lease sonrası başka worker'a geçiyor (test).
- [x] Yeni sahte ajan sadece YAML ekleyerek devreye giriyor.

✅ (2026-12-13) Testler: `backend/tests/test_sprint1_acceptance.py`. Eşzamanlılık testlerinin `FOR UPDATE SKIP LOCKED`
kaldırıldığında kırıldığı ayrıca doğrulandı.

## Sprint 2 — Canlı dijital ofis arayüzü
- [x] Redis pub/sub → WebSocket yayını, `TASARIM.md` §7'deki olay tipleri
- [x] Ofis sahnesi: odalar, ajan masaları, durum renkleri/animasyonu, konuşma balonu
- [x] Ajan detay paneli (mevcut görev, son olaylar)
- [x] Kanban görev panosu, canlı güncellenen
- [x] Alttaki prompt çubuğu (bu sprintte prompt sabit bir sahte görev ağacı oluşturur)

**Bitti sayılır:** Prompt girildiğinde sahte ajanların masalarında "çalışıyor" duruma geçtiği,
görevlerin kanban'da sütun değiştirdiği, sayfa yenilenince durumun geri geldiği tarayıcıda görülüyor.

✅ (2026-12-13) Tarayıcıda doğrulandı: `frontend/e2e/office.e2e.cjs` (`npm run e2e`) prompt verir, masaların
"Çalışıyor"a geçtiğini, bir görevin Bekliyor → Çalışılıyor → Tamamlandı sütunlarından geçtiğini, yenilemeden önce
ve sonra pano sayılarının aynı olduğunu ve 10 görevin bittiğini kontrol eder; konsolda hata olmamalı.
Backend testleri: `backend/tests/test_live_events.py`. Backend yeniden başlatılınca arayüzün kendiliğinden
yeniden bağlandığı da elle denendi.

## Sprint 3 — Gerçek ajan çalışma ortamı + Proje Müdürü
- [x] ~~Claude Agent SDK ile~~ Claude (Messages API, kendi araç döngümüz) ile ajan çalıştırıcı: kart → sistem
      prompt'u, izinli araçlar, limitler (karar ve gerekçe: `TASARIM.md` §5.1)
- [x] Proje Dosyası okuma/yazma araçları (ajanlar bölüm okur/yazar, Pydantic doğrulaması, revizyon)
- [x] `agent.speech` ve otomatik `activity` olayları
- [x] Token/maliyet sayacı, bütçe aşımında `failed`
- [x] `proje-muduru`: prompt + yüklenen dosya listesinden görev ağacı üretir (yapılandırılmış çıktı), sınırlar dahil
- [x] Testlerde sahte LLM istemcisi; gerçek çağrılar `-m live`

**Bitti sayılır:** "Ekteki proje için teklif hazırla" prompt'u mantıklı bir görev ağacına dönüşüyor;
geçersiz yetenek adı içeren plan reddedilip yeniden isteniyor; maliyet arayüzde görünüyor.

✅ (2026-12-13) Sahte LLM ile doğrulandı, gerçek model ile **bekliyor**:
- Geçersiz yetenekli plan: `tests/test_sprint3.py::test_invalid_capability_plan_is_rejected_and_requested_again`
  — araç planı reddeder, hata mesajı geçerli yetenekleri listeler, model düzeltir, plan alt görevler olarak panoya
  eklenir. Board da planı ayrıca kontrol eder (boyut, derinlik, proje sınırı, yetenek).
- Maliyet arayüzde: `npm run e2e` (`LLM_MODE=fake`) prompt → planlama görevi → Proje Müdürü'nün planı (9 görev)
  → hepsi biter; başlıkta proje maliyeti, kartlarda görev maliyeti, ajan panelinde harcama görünür
  (`docs/img/sprint3-ofis.png`). Sahte modda maliyet kartlardaki `used_tokens` ile simüle edilir.
- Gerçek istemcinin istek gövdesi ve yanıt/kullanım ayrıştırması sahte HTTP ile test edildi
  (`tests/test_llm_client.py`).
- **Açık:** "mantıklı görev ağacı" gerçek modelle henüz denenmedi (bu ortamda API anahtarı yok).
  `.env`'e `ANTHROPIC_API_KEY` yazıp `LLM_MODE=live` ile `cd backend && uv run pytest -m live` çalıştırılınca
  `test_live_planner_builds_a_sensible_tree` doğrular.

## Sprint 4 — MVP: Proje okuma + BOM + Fiyatlandırma + Excel
- [ ] `mcp_servers/eplan_reader`: EPLAN parça listesi XML'i ve PLC atama listesini okuyup yapılandırılmış veri döner
- [ ] `proje-okuyucu` ajanı: `meta`, `io_list`, `devices`, `bom` bölümlerini doldurur; belirsizlikleri `open_questions`'a yazar
- [ ] `mcp_servers/pricing_db`: kendi fiyat tablomuz (CSV/Excel içe aktarma ile doldurulur), sipariş no ile arama
- [ ] `arastirmaci` ajanı: web arama + sayfa okuma; datasheet ve fiyat tahmini (kaynak URL'siyle)
- [ ] `fiyatlandirma` ajanı + `generators/excel`: Malzeme / İşçilik / Özet sayfaları, formüllü, kur ve marj parametreli
- [ ] Arayüz: yükleme, `open_questions` cevaplama, Excel indirme

**Bitti sayılır:** Test setindeki en az 3 geçmiş proje için üretilen BOM, elle hazırlanmış BOM ile
kalem bazında karşılaştırılıyor (eşleşme oranı raporlanıyor); her fiyat satırında kaynak ve tarih var;
Excel'de toplamlar formül.

## Sprint 5 — Onaylar ve güvenilirlik
- [ ] Onay kapıları (kartta `approval_required_for`), onay kutusu arayüzü, karar sonrası görevin devamı
- [ ] Hata görünürlüğü: başarısız görev, hata nedeni, "yeniden dene" düğmesi
- [ ] Proje başına görev sayısı/derinlik (✅ Sprint 3'te geldi) ve günlük maliyet sınırı
- [ ] Denetim kaydı görüntüleyici

**Bitti sayılır:** Teklif onaylanmadan "gönderildi" olarak işaretlenemiyor; sınır aşan plan durduruluyor ve kullanıcıya soruluyor.

## Sprint 6 — PLC ajanı (TIA'sız)
- [ ] PLC IR Pydantic şeması + doğrulayıcı (tanımsız tag, çift atanmış çıkış, eksik güvenlik onayı vb.)
- [ ] Standart blok kütüphanesi tanımları (FB_Motor, FB_Valve, FB_AnalogScale, FB_Alarm) — arayüz bilgileriyle
- [ ] `generators/plc`: IR → SCL kaynak dosyaları (+ tag tablosu), altın çıktı testleri
- [ ] `plc-yazilim` ajanı: `process` + `io_list` → IR; doğrulayıcı hatalarını kendi düzeltir
- [ ] Güvenlik bayrakları otomatik onay isteğine dönüşüyor

**Bitti sayılır:** Örnek bir konveyör/istasyon prosesi için geçerli IR ve SCL çıktısı üretiliyor;
doğrulayıcı kasıtlı bozulmuş IR'lerdeki hataların tamamını yakalıyor.

## Sprint 7 — TIA Portal köprüsü (Windows)
- [ ] `mcp_servers/tia_bridge` (C# / .NET, TIA Portal Openness): proje aç/oluştur, kaynak içe aktar,
      bloktan üret, derle, derleme mesajlarını döndür, dışa aktar
- [ ] Köprü ayrı makinede çalışır; backend ile kimlik doğrulamalı bağlantı
- [ ] Derleme hatası → `plc-yazilim` düzeltme döngüsü (en fazla N tur)
- [ ] LAD hedefi: IR → SimaticML / SIMATIC SD generator'ı, altın testler
- [ ] PLCSIM Advanced ile basit senaryo testleri (giriş ver, çıkış bekle)

**Bitti sayılır:** Sprint 6'daki örnek proje TIA Portal'da hatasız derleniyor ve PLCSIM'de temel senaryolar geçiyor.

## Sprint 8 — HMI ajanı
- [ ] HMI IR şeması, ekran şablonları (header, navigasyon, faceplate'ler)
- [ ] `hmi-tasarim` ajanı: `plc_ir` + `io_list` → ekran listesi, tag bağlama, alarm listesi
- [ ] `generators/hmi` + köprü üzerinden WinCC Unified'a içe aktarma

**Bitti sayılır:** Örnek proje için açılış, genel bakış, istasyon ve alarm ekranları TIA'da oluşuyor ve tag'ler bağlı.

## Sonrası (sıralama sonra belirlenecek)
- Dokümantasyon ajanı (fonksiyon tarifi, I/O listesi PDF'i), FAT test ajanı, satın alma ajanı
- Arayüzden ajan kartı oluşturma/düzenleme
- Geçmiş projelerden öğrenen fiyat/işçilik tahmini
- Çok kullanıcılı yapı ve yetkilendirme

---

## Başlamadan önce kullanıcının hazırlayacakları
- [ ] 3–5 geçmiş proje: EPLAN parça listesi XML'i, PLC atama listesi, hazırlanmış teklif Excel'i (test seti)
- [ ] Mevcut fiyat listeleri (distribütör/kendi teklifleri), CSV veya Excel
- [ ] Kendi standart blokların (varsa) ve isimlendirme kuralların
- [ ] Anthropic API anahtarı (`.env`)
- [ ] Sprint 7 için: TIA Portal V20 + Openness kurulu Windows makine/VM, PLCSIM Advanced
