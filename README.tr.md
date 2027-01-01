<p align="center">
  <img src="assets/banner.svg" alt="uv-spark banner" width="100%">
</p>

<h1 align="center">
  <img src="assets/logo.svg" alt="uv-spark logo" width="38" height="38" valign="middle">
  &nbsp;uv-spark
</h1>

<p align="center">
  <a href="README.md"><strong>English</strong></a> | <strong>Türkçe</strong>
</p>

---

**`uv-spark`, tek bir komutla sizin için çalışmaya hazır bir Python projesi oluşturur.** Projeye bir ad verirsiniz ve nasıl bir uygulama istediğinizi seçersiniz. `uv-spark` klasörleri açar, başlangıç kodunu yazar, kütüphaneleri kurar, kontrolleri çalıştırır ve hepsini ilk Git kaydınız (commit) olarak saklar.

Deneyimli bir yazılımcı olmanız gerekmez. Bu sayfa sıfırdan başlar ve adım adım ilerler.

```bash
uv run bootstrap.py ilk-uygulamam
```

Teknik olarak `uv-spark`, [uv](https://astral.sh) üzerine kurulu, harici bağımlılığı olmayan, çapraz platform bir proje oluşturma aracıdır. Aynı işi yapan iki başlatıcısı vardır: `bootstrap.py` (Windows, Linux, macOS) ve `bootstrap.ps1` (Windows PowerShell).

## İçindekiler

- [Hangi sorunu çözer?](#what)
- [Karşılaşacağınız kavramlar](#words)
- [`uv-spark` neden fark yaratır?](#why)
- [1. Adım: Gerekenleri kurun](#install)
- [2. Adım: `uv-spark`'ı indirin](#download)
- [3. Adım: İlk projenizi oluşturun](#first)
- [4. Adım: Çalıştırın](#run)
- [Uygulama türünüzü seçin](#types)
- [Yeni projenin içinde ne var?](#inside)
- [Tüm seçenekler](#options)
- [Günlük komutlar](#daily)
- [Masaüstü uygulamaları](#desktop)
- [Mobil uygulamalar](#mobile)
- [Projenizi GitHub'a yükleyin](#github)
- [Sorun giderme](#help)
- [Bakımcılar için](#maintainers)

---

<a id="what"></a>
## Hangi sorunu çözer?

Yeni bir projede, ilk gerçek kod satırını yazmadan önce çoğu zaman saatler harcanır: klasör açmak, kütüphane seçmek, test altyapısı kurmak, Git'in neyi yok sayacağını belirlemek, otomatik kontroller eklemek. `uv-spark` bu hazırlığı sizin yerinize, her seferinde aynı şekilde yapar.

| Elle yaparsanız | `uv-spark` ile |
| :--- | :--- |
| Klasör ve dosyaları tek tek açarsınız | Klasör yapısı hazır gelir |
| Kütüphaneleri kurup sürümlerin uymasını umarsınız | Kütüphaneler kurulur, tam sürümleri `uv.lock` dosyasına yazılır |
| Testler ve kod kontrolleri "sonraya" kalır | İlk dakikadan itibaren kurulu ve çalışır durumdadır |
| Yapay zekâ kod asistanlarının proje kuralı yoktur | `AGENTS.md` onlara projenizde nasıl çalışacaklarını söyler |

`uv-spark` uygulamanızın özelliklerini sizin yerinize **yazmaz**. Üzerine geliştirme yapacağınız temiz ve çalışan bir başlangıç noktası verir.

<a id="words"></a>
## Karşılaşacağınız kavramlar

| Kavram | Sade anlamı |
| :--- | :--- |
| **Terminal** | Komut yazdığınız pencere. Windows'ta **PowerShell** veya **Terminal**, macOS ve Linux'ta **Terminal** uygulamasını açın. |
| **İskelet oluşturma (scaffold / bootstrap)** | Bir projenin başlangıç yapısını hazırlamak. |
| **uv** | Python'u ve projenizin ihtiyaç duyduğu kütüphaneleri yöneten hızlı bir araç. |
| **Git** | Dosyalarınızın geçmişini tutan araç. **Commit**, kaydedilmiş bir anlık görüntüdür. |
| **Bağımlılık** | Projenizin kullandığı hazır kütüphane. |
| **`uv.lock`** | Kütüphanelerin tam sürüm listesi. Proje başka bilgisayarda da aynı şekilde kurulur. |
| **CLI** | Komut yazarak kullanılan program. |
| **TUI** | Terminalin içinde çalışan, panelli ve düğmeli program. |
| **API** | Başka programların sizin programınızla konuşma yolu. |
| **Test** | Kodunuzun çalışıp çalışmadığını kontrol eden küçük kod parçası. |
| **Lint / format** | Hataları ve yazım düzenini otomatik denetlemek (`ruff` yapar). |
| **`just`** | Uzun komutlara kısa adlar veren araç. |
| **CI** | Kodunuzu GitHub'a yüklediğinizde otomatik çalışan kontroller. |
| **`AGENTS.md`** | Yapay zekâ kod asistanları için kural kitabı. |
| **ADR** | "Mimari Karar Kaydı": önemli bir tasarım kararını anlatan kısa not. |

<a id="why"></a>
## `uv-spark` Neden Fark Yaratır?

| Özellik | Standart `uv` Şablonları (Cookiecutter / Copier) | `uv-spark` |
| :--- | :--- | :--- |
| **Şablon Motoru** | `cookiecutter` veya `copier` + Jinja2 gerektirir | **Sıfır dış bağımlılık** (`bootstrap.py` + yerel `bootstrap.ps1`) |
| **Başlatıcı Eşitliği** | Tek dil/motor bağımlılığı | Python ve PowerShell başlatıcıları **bayt düzeyinde birebir aynı** dosyaları üretir |
| **Arayüz Yığınları** | Sadece boş paket yapısı | **6 tam arayüz yığını** (`streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio`) + CLI çekirdeği |
| **Masaüstü Derleme & Kurulum** | Manuel yapılandırma gerekir | **PyInstaller + Nuitka C derlemesi** + **Inno Setup (`Setup.exe`), `.dmg`, `.deb`, `.sh`** |
| **Mobil & Donanım Erişimi** | Desteklenmez | **Flet (Flutter) mobil yığını**, ekran profilleri ve 3 katmanlı Bluetooth/NFC/sensör altyapısı |
| **AI Agent Kuralları** | Yok | Soğuk başlangıç sızıntılarını ve mimari bozulmayı önleyen **`AGENTS.md` + `ADR-0001`** |
| **Çevrimdışı Kalite Kapıları** | Temel `pytest` | **%100 çevrimdışı** `ruff check`, `ruff format --check`, `compileall`, `pytest` ve yerel `pre-commit` |

"Soğuk başlangıç sızıntısı", ağır bir kütüphanenin henüz gerekmediği hâlde program açılır açılmaz yüklenmesidir. Açılışı yavaşlatır. Yeni projenizdeki bir test bunu denetler.

<a id="install"></a>
## 1. Adım: Gerekenleri kurun

Bunu her bilgisayarda yalnızca bir kez yaparsınız.

| Araç | Ne işe yarar | Sürüm |
| :--- | :--- | :--- |
| **[uv](https://astral.sh)** | `uv-spark`'ı çalıştırır ve kütüphaneleri kurar | `0.5+` önerilir |
| **Git** | Projenizin geçmişini tutar | Güncel herhangi bir sürüm |
| **Python** | Programlama dili | `3.12+` (yoksa `uv` normalde sizin için indirir) |

Proje oluşturulurken kütüphaneler indirildiği için **internet bağlantısı** da gerekir.

### Windows (PowerShell)

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
winget install --id Git.Git -e
```

### macOS

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
xcode-select --install   # Git'i kurar
```

### Linux (Debian / Ubuntu)

```bash
sudo apt update && sudo apt install git curl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Kurulumu kontrol edin

Terminali kapatıp yeniden açın ve şunları yazın:

```bash
uv --version
git --version
```

İkisi de bir sürüm numarası gösteriyorsa hazırsınız.

### Git'e kim olduğunuzu söyleyin

Git her kayda adınızı yazar. Bu bilgi eksikse `uv-spark` hiçbir şey oluşturmadan durur.

```bash
git config --global user.name "Adınız Soyadınız"
git config --global user.email "siz@ornek.com"
```

<a id="download"></a>
## 2. Adım: `uv-spark`'ı indirin

```bash
git clone https://github.com/ismailozbakir/uv-spark
cd uv-spark
```

İlk satır `uv-spark`'ı indirir, ikinci satır klasörünün içine girer. **3. Adımdaki komutları bu klasörde çalıştırın.**

<a id="first"></a>
## 3. Adım: İlk projenizi oluşturun

Aşağıdaki komutlardan **birini** seçin.

**Windows, Linux veya macOS:**

```bash
uv run bootstrap.py ilk-uygulamam
```

**Windows PowerShell (Python betiğini çağırmadan):**

```powershell
.\bootstrap.ps1 ilk-uygulamam
```

PowerShell betik çalıştırmanın devre dışı olduğunu söylerse [Sorun giderme](#help) bölümüne bakın.

> **macOS veya Linux mu kullanıyorsunuz?** Varsayılan hedef sistem Windows'tur. GitHub'daki otomatik kontrollerin sizin sisteminizde çalışması için sisteminizi ekleyin:
> `uv run bootstrap.py ilk-uygulamam --platforms macos` (veya `--platforms linux`).

### Şimdi ne olacak?

1. `uv-spark`, `uv` ve Git'in hazır olup olmadığını kontrol eder.
2. `uv-spark` klasörünün içinde `projects/ilk-uygulamam` klasörünü oluşturur.
3. Başlangıç dosyalarını yazar.
4. Kütüphaneleri indirip kurar.
5. Kod kontrollerini ve testleri çalıştırır.
6. Her şeyi ilk Git kaydı olarak saklar.

İlk çalıştırma, internet hızınıza ve uygulama türüne göre birkaç dakika sürebilir. Bittiğinde buna benzer bir satır görürsünüz:

```text
[OK] 'ilk-uygulamam' (Windows, ui=none) bootstrapped in '.../uv-spark/projects/ilk-uygulamam'!
```

Bir adım başarısız olursa `uv-spark` yarım kalan klasörü siler. Sorunu giderip aynı komutu yeniden çalıştırabilirsiniz.

### Proje adı kuralları

- İngiliz alfabesindeki harfleri, rakamları, nokta (`.`), alt çizgi (`_`) ve tire (`-`) kullanın.
- Ad bir harf veya rakamla başlamalıdır.
- Boşluk ve `ç`, `ğ`, `ı`, `İ`, `ö`, `ş`, `ü` gibi Türkçe karakterler **kullanmayın**.
- Adı noktayla bitirmeyin.
- `CON`, `NUL`, `COM1` gibi Windows'un ayırdığı adları kullanmayın.

Doğru: `ilk-uygulamam`, `rapor_araci`. Kabul edilmez: `ilk uygulamam`, `raporlayıcı`.

<a id="run"></a>
## 4. Adım: Çalıştırın

```bash
cd projects/ilk-uygulamam
uv run just run
```

Şunu görmelisiniz:

```text
ilk-uygulamam v0.1.0 ready.
```

Projeniz çalışıyor. Şimdi sağlık kontrolü yapın:

```bash
uv run just check
```

Bu komut tüm kod kontrollerini ve testleri çalıştırır. Hata vermeden bitiyorsa her şey yolundadır.

Ardından klasörü bir kod düzenleyicide (örneğin VS Code) açın, `main.py` içindeki mesajı değiştirin ve `uv run just run` komutunu yeniden çalıştırın.

> `just` aracını ayrıca kurmanız gerekmez. Her yeni projenin içine kurulu gelir; komutların `uv run` ile başlamasının nedeni budur.

<a id="types"></a>
## Uygulama türünüzü seçin

3. Adımdaki komuta `--ui <tür>` (PowerShell'de `-Ui <tür>`) ekleyin. Eklemezseniz komut satırı projesi oluşur.

| `--ui` | Ne elde edersiniz | Ne için uygun | İlk düzenleyeceğiniz dosya | `uv run just run` ne yapar |
| :--- | :--- | :--- | :--- | :--- |
| *(verilmezse)* | Komut satırı programı | Betikler, arka plan servisleri, sunucu mantığı | `main.py` | Terminale yazı basar |
| `streamlit` | Koyu temalı web sayfaları | Veri panoları, yapay zekâ araçları | `app.py` | `http://127.0.0.1:8501` adresinde yayın açar |
| `textual` | Terminal arayüzü (TUI) | Terminalden veya sunucuda kullanılan araçlar | `tui/app.py` | Terminalin içinde açılır (`Ctrl+Q` ile çıkılır) |
| `fastapi` | Web sayfası + REST API | Web servisleri | `web/app.py` | `http://127.0.0.1:8000` adresinde yayın açar (API belgeleri: `/docs`) |
| `desktop` | Pencereli uygulama (`PySide6`) | Bilgisayara kurulan programlar | `desktop/app.py` | Bir pencere açar |
| `mobile` | Telefon uygulaması (`Flet`, Flutter tabanlı) | Android ve iOS uygulamaları | `mobile/app.py` | Telefon boyutunda bir pencere açar |
| `gradio` | Yapay zekâ / makine öğrenmesi deneme sayfası | Modelinizi başkalarına denetmek | `ui/app.py` | `http://127.0.0.1:7860` adresinde yayın açar |

Web türlerinde (`streamlit`, `fastapi`, `gradio`) sayfa kendiliğinden açılmazsa adresi tarayıcınıza yazın. `127.0.0.1` "yalnızca bu bilgisayar" demektir. Programı durdurmak için terminalde `Ctrl+C` tuşlarına basın.

Örnekler (`uv-spark` klasöründe çalıştırın):

```bash
uv run bootstrap.py web-portal --ui fastapi
uv run bootstrap.py echo-bot --ui gradio
```

<a id="inside"></a>
## Yeni projenin içinde ne var?

```text
ilk-uygulamam/
├── main.py                  # komut satırı programının başladığı yer
├── core/                    # ortak yapı taşları
│   ├── version.py           # sürüm numarasını okur
│   └── io_utils.py          # güvenli dosya yazma
├── tests/                   # otomatik testler
├── scripts/bump.py          # sürüm numarasını yükseltir
├── assets/catalog.json      # kodun dışında tutulan liste ve kurallar
├── docs/adr/                # tasarım kararı notları
├── .github/workflows/       # GitHub'daki otomatik kontrol ve yayınlar
├── AGENTS.md                # yapay zekâ kod asistanları için kurallar
├── README.md                # projenizin kendi kılavuzu
├── CHANGELOG.md             # her sürümde neyin değiştiği
├── pyproject.toml           # ad, sürüm, kütüphaneler ve ayarlar
├── uv.lock                  # kütüphanelerin tam sürümleri
├── justfile                 # kısa komut adları
├── .env.example             # gizli anahtarlar için örnek dosya
└── .pre-commit-config.yaml  # her kayıttan önce çalışabilen kontroller
```

`io_utils.py` içindeki "güvenli dosya yazma", bir dosyanın ya tamamen yazılması ya da hiç değişmemesi demektir. Ayrıca SHA-256 "parmak izi" ile dosyanın sonradan değiştirilip değiştirilmediği anlaşılabilir.

Bazı uygulama türleri kendi dosyalarını ekler:

| Seçim | Eklenen dosyalar |
| :--- | :--- |
| `--ui streamlit` | `app.py`, `pages/`, `.streamlit/config.toml` |
| `--ui textual` | `tui/` |
| `--ui fastapi` | `web/` (HTML sayfası dahil), `tests/test_web_api.py` |
| `--ui desktop` | `desktop/`, `scripts/` içinde paketleme ve kurulum betikleri |
| `--ui mobile` | `mobile/`, `scripts/build_mobile.py` |
| `--ui gradio` | `ui/` |
| `--with-worker-pool` | `core/worker_pool.py`, `tests/test_worker_pool.py` |

<a id="options"></a>
## Tüm seçenekler

| Python (`bootstrap.py`) | PowerShell (`bootstrap.ps1`) | Açıklama |
| :--- | :--- | :--- |
| `project_name` | `-ProjectName` | Yeni proje klasörünün adı (`[A-Za-z0-9][A-Za-z0-9._-]*`; Windows ayrılmış aygıt adları engellenir). |
| `--platforms ...` | `-Platforms ...` | GitHub kontrolleri ve ADR-0001 için hedef sistemler: `windows`, `linux`, `macos` veya `all` (varsayılan: `Windows`). |
| `--ui <yigin>` | `-Ui <yigin>` | İsteğe bağlı uygulama türü: `streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio` (varsayılan: yalnızca komut satırı). |
| `--release-mode <mod>` | `-ReleaseMode <mod>` | GitHub Release için masaüstü programının paketlenme biçimi (yalnızca `--ui desktop`): `onefile` (varsayılan), `onedir`, `nuitka-onefile`, `nuitka-onedir`. |
| `--with-worker-pool` | `-WithWorkerPool` | İşleri bir SQLite dosyasında saklayan arka plan iş kuyruğunu (`AsyncWorkerPool`) ve testlerini ekler. Uzun süren işler için kullanışlıdır. |
| `--template-dir <yol>` | `-TemplateDir <yol>` | `AGENTS.md`, `worker_pool.py`, `test_worker_pool.py` dosyalarının bulunduğu klasör (varsayılan: betiğin klasörü). Yeni başlayanlar görmezden gelebilir. |
| `--output-dir <yol>` | `-OutputDir <yol>` | Yeni proje klasörünün oluşturulacağı yer (varsayılan: `<betik_dizini>/projects`). |

Yerleşik yardımı görmek için:

```bash
uv run bootstrap.py --help
```

```powershell
.\bootstrap.ps1 -Help
```

### Diğer örnekler: Python (Windows, Linux, macOS)

```bash
uv run bootstrap.py my-api
uv run bootstrap.py batch-eval --platforms windows,linux --with-worker-pool
uv run bootstrap.py web-portal --ui fastapi
uv run bootstrap.py mac-win-tool --platforms windows,macos --ui textual
uv run bootstrap.py desktop-tool --platforms windows,macos --ui desktop --release-mode nuitka-onefile
uv run bootstrap.py field-app --platforms all --ui mobile
uv run bootstrap.py echo-bot --ui gradio
uv run bootstrap.py ai-studio --platforms all --ui streamlit --with-worker-pool
```

### Diğer örnekler: Windows PowerShell

```powershell
.\bootstrap.ps1 my-api
.\bootstrap.ps1 batch-eval -Platforms windows,linux -WithWorkerPool
.\bootstrap.ps1 web-portal -Ui fastapi
.\bootstrap.ps1 mac-win-tool -Platforms windows,macos -Ui textual
.\bootstrap.ps1 desktop-tool -Ui desktop -ReleaseMode nuitka-onedir
.\bootstrap.ps1 field-app -Ui mobile
.\bootstrap.ps1 echo-bot -Ui gradio
.\bootstrap.ps1 ai-studio -Platforms all -Ui streamlit -WithWorkerPool
```

<a id="daily"></a>
## Projenizdeki günlük komutlar

Bu komutları `uv-spark` klasöründe değil, **kendi projenizin klasöründe** çalıştırın.

| Komut | Ne yapar |
| :--- | :--- |
| `uv run just` | Kullanabileceğiniz tüm komutları listeler |
| `uv run just run` | Uygulamanızı başlatır |
| `uv run just test` | Testleri çalıştırır (internet gerekmez) |
| `uv run just lint` | Dosyaları değiştirmeden hata ve biçim sorunlarını arar |
| `uv run just fmt` | Kodun biçimini otomatik düzenler |
| `uv run just check` | Tüm kontrolleri ve testleri tek seferde çalıştırır |
| `uv run just bump 0.2.0` | Testleri çalıştırır, sürüm numarasını yükseltir ve `CHANGELOG.md` dosyasını günceller |

### Basit bir günlük çalışma düzeni

1. Kodunuzu değiştirin.
2. Deneyin: `uv run just run`
3. Düzenleyin: `uv run just fmt`
4. Kontrol edin: `uv run just check`
5. Kaydedin: `git add -A` ve ardından `git commit -m "değişikliğinizi anlatın"`

### İşinize yarayacak ekler

- **Kütüphane eklemek:** `uv add requests` (`requests` yerine ihtiyacınız olan kütüphaneyi yazın).
- **Her kayıttan önce otomatik kontrol** (proje başına bir kez): `uv run pre-commit install`
- **Gizli anahtarlar:** `.env.example` dosyasını `.env` adıyla kopyalayıp anahtarlarınızı oraya yazın. Git `.env` dosyasını yok sayar. Kodunuzun bu dosyayı ayrıca okuması gerekir; örneğin `uv run --env-file .env python main.py`. Anahtarları asla doğrudan kodun içine yazmayın.

<a id="desktop"></a>
## Masaüstü Paketleme ve Yerel Kurulum Sihirbazları (`--ui desktop`)

Programınızı kullanacak kişilerde Python olmayabilir. Programı onlara vermenin iki yolu vardır:

- **Taşınabilir (portable) paket:** Python kurmadan çalışacak şekilde paketlenmiş programınız.
- **Kurulum sihirbazı:** programı bilgisayara kuran kurulum dosyası.

### Taşınabilir paketler

```bash
uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]
```

| Mod | Araç | Sonuç |
| :--- | :--- | :--- |
| `onedir` (varsayılan) | PyInstaller | Program ve dosyalarını içeren bir klasör |
| `onefile` | PyInstaller | Tek dosya: paylaşması kolay, açılışı daha yavaş |
| `nuitka-onedir` | Nuitka | C üzerinden derlenmiş, klasör hâlinde |
| `nuitka-onefile` | Nuitka | C üzerinden derlenmiş, tek dosya |

Nuitka bir C derleyicisi ister ve çok daha uzun sürer. Emin değilseniz varsayılanı kullanın. `--run` eklerseniz program derlendikten hemen sonra açılır. Sonuçlar `dist/` klasörüne yazılır.

### Kurulum sihirbazları

```bash
uv run just installer [pyinstaller|nuitka] [--no-winget]
```

- **Windows:** Inno Setup ile `dist/<proje>-Setup.exe` üretir (Inno Setup eksikse `winget` ile otomatik kurulur; `--no-winget` ile kapatılabilir).
- **macOS:** Yerleşik `hdiutil` ile sıkıştırılmış `dist/<proje>-<versiyon>.dmg` disk kalıbı oluşturur.
- **Linux:** `.tar.gz` arşivi, SHA-256 doğrulamalı kendi kendini açan `-linux-installer.sh` (`--uninstall` destekler) ve `dpkg-deb` varsa `.deb` paketi üretir.

`<proje>`, proje adınızın küçük harfli hâlidir.

**Önemli:** Her sistemin dosyasını o sistemde üretin: Windows dosyasını Windows'ta, macOS dosyasını macOS'ta. GitHub yayın otomasyonu, seçtiğiniz her sistem için taşınabilir programı derleyebilir.

<a id="mobile"></a>
## Mobil Geliştirme ve 3 Katmanlı Donanım Erişimi (`--ui mobile`)

Uygulamayı telefon olmadan bilgisayarınızda deneyebilirsiniz. Telefon boyutunda bir pencerede açılır.

```bash
uv run just run              # android (412x915) veya .env içindeki APP_VIEWPORT
uv run just run iphone       # 393x852
uv run just run compact      # 375x667
uv run just run tablet       # 768x1024
uv run just run 480x960      # istediğiniz özel GENİŞLİKxYÜKSEKLİK
```

Tercih ettiğiniz boyutun kalıcı olması için `.env` dosyasına `APP_VIEWPORT=iphone` gibi bir satır yazın.

### Uygulamayı derlemek

```bash
uv run just build-mobile apk # apk, aab, ipa, web, windows, linux, macos
```

| Hedef | Nedir |
| :--- | :--- |
| `apk` | Android kurulum dosyası, deneme için uygundur |
| `aab` | Google Play'de yayımlamak için kullanılan biçim |
| `ipa` | iPhone / iPad uygulaması (Xcode kurulu bir Mac ve Apple imzası gerekir) |
| `web` | Web sitesi sürümü |
| `windows`, `linux`, `macos` | Masaüstü sürümü (ilgili sistemde derleyin) |

İlk derleme Flutter gibi büyük araçları indirir ve uzun sürebilir.

### Telefonun donanımını kullanmak

`pyproject.toml` (`[tool.flet]`) içinde üç seviye için yorum satırı hâlinde örnekler bulunur. Yalnızca ihtiyacınız olanı açarsınız.

1. **Hazır sensör eklentileri:** örneğin `flet-camera` ve `flet-geolocator`.
2. **Yerel köprüler:** Bluetooth ve NFC gibi özellikler için `pyjnius` (Android) ve `pyobjus` (iOS).
3. **Kendi Flutter eklentileriniz:** `mobile/extensions/` klasörüne konur.

<a id="github"></a>
## Projenizi GitHub'a yükleyin (isteğe bağlı)

1. [github.com](https://github.com) üzerinde yeni ve **boş** bir depo açın (orada README eklemeyin).
2. Proje klasörünüzde aşağıdaki komutları kendi adresinizle çalıştırın:

```bash
git remote add origin https://github.com/KULLANICI-ADINIZ/ilk-uygulamam.git
git push -u origin HEAD
```

Bundan sonra GitHub sizin için iki iş yapar:

- **Kontroller (CI):** Kod yüklediğinizde (push) veya pull request açtığınızda, kontroller ve testler `--platforms` ile seçtiğiniz sistemlerde çalışır. Yalnızca belge dosyalarındaki (`.md`, `LICENSE`) değişiklikler bunları başlatmaz.
- **Yayınlar:** `uv run just bump 0.2.0` komutunu çalıştırın, değişiklikleri commit'leyin ve `main` veya `master` dalına yükleyin. Ardından bir GitHub Release yayımlanır. Masaüstü projelerinde seçilen her sistem için paketlenmiş program da eklenir (kurulum sihirbazları eklenmez).

<a id="help"></a>
## Sorun giderme

| Gördüğünüz mesaj | Anlamı | Ne yapmalı |
| :--- | :--- | :--- |
| `uv was not found on PATH` | `uv` kurulu değil veya terminal yeniden açılmadı | [1. Adımı](#install) uygulayın ve yeni bir terminal açın |
| `git was not found on PATH` | Git kurulu değil | Git'i kurun |
| `Missing git configuration: user.name, user.email` | Git kim olduğunuzu bilmiyor | [1. Adımdaki](#install) iki `git config` komutunu çalıştırın |
| Sonu `Target directory already exists` ile biten uzun bir hata | Bu adla bir proje zaten var | Başka bir ad seçin ya da artık gerekmiyorsa `projects/` altındaki eski klasörü silin |
| `Invalid project_name` | Adda boşluk veya desteklenmeyen karakter var | `ilk-uygulamam` gibi bir ad kullanın |
| `--release-mode ... requires --ui desktop` | Bu seçenek yalnızca masaüstü uygulamalarında çalışır | `--ui desktop` ekleyin veya `--release-mode` seçeneğini kaldırın |
| PowerShell: `running scripts is disabled on this system` (Türkçe Windows'ta: "bu sistemde betik çalıştırma devre dışı...") | Windows varsayılan olarak betikleri engeller | `powershell -ExecutionPolicy Bypass -File .\bootstrap.ps1 ilk-uygulamam` komutunu çalıştırın (yalnızca bu çalıştırmaya izin verir) |
| ``justfile does not contain recipe `run` `` | Hâlâ `uv-spark` klasöründesiniz | Projenize geçin: `cd projects/ilk-uygulamam` |
| Kütüphaneler indirilirken hata | İnternet yok veya bir vekil sunucu (proxy) engelliyor | Bağlantıyı kontrol edip komutu yeniden çalıştırın |
| Web sayfası açılmıyor | Tarayıcı açılmadı veya bağlantı noktası (port) dolu | Adresi elle yazın ve terminaldeki mesajları okuyun |

<a id="maintainers"></a>
## 🛠️ Bakım: Sürüm Yönetimi ve Yayınlar

**Bu bölüm yalnızca `uv-spark`'ın kendisini geliştirenler içindir.** Sadece proje oluşturmak için kullanıyorsanız atlayabilirsiniz.

`uv-spark`, ürettiği projelere öğrettiği otomasyon deseniyle kendi sürümlerini yönetir - ancak katı biçimde depo kapsamındadır: şablonlar (`bootstrap.py`, `bootstrap.ps1`, `worker_pool.py`, `AGENTS.md`) bu depoya sürüm çıpası olarak bağlanmaz; üretilen projeler kendi `version` alanlarını ve `uv run just bump` kısayolunu korur.

### Sürüm Çapası

- [`pyproject.toml`](pyproject.toml) → `[project] version` tek doğruluk kaynağıdır (`uv version` ile `uv.lock` ile eşitlenir; `package = false` - depo araçları kaynaktan çalışır).
- [`.python-version`](.python-version) bakım ortamını CI kapılarının kullandığı aynı Python 3.12 sürümüne sabitler.
- [`CHANGELOG.md`](CHANGELOG.md) Keep a Changelog biçimini izler; beyan edilen her sürümün bir `## [v<surum>]` bölümü olmalıdır.

### Sürüm Yayımlama

```bash
uv run just bump 0.2.0          # tekrar çalıştırılabilir (idempotent); başındaki "v" tolere edilir
```

`uv run just bump`, kök `justfile`'ın `bump` tarifesi üzerinden uyarlanmış `scripts/bump.py` motorunu çalıştırır (llm-eval-lab bakım iş akışı):

1. katı `MAJOR.MINOR.PATCH` SemVer doğrular,
2. `uv version` ile `pyproject.toml` + `uv.lock` dosyalarını eşitler (uv yoksa doğrudan düzenleme yedeğine düşer),
3. `git log <en-son-etiket>..HEAD` kayıtlarından türetilen `## [v0.2.0]` CHANGELOG bölümünü en üste ekler (`feat` → Added, `fix` → Fixed, diğer tümü → Changed; `chore(release)` commit'leri hariç tutulur; mevcut elle yazılmış bölümler asla ezilmez; `TODO:` yer tutucuları asla yazılmaz),
4. tüm beklentileri `pyproject.toml` dosyasından dinamik olarak okuyan sürüm eşitleme koruması `tests/test_repo_version.py` test paketini koşar (sürüm değerleri asla sabit kodlanmaz).

Oluşturulan bölümü gözden geçirin, ardından commit'leyip `main` dalına push'layın:

```bash
git add pyproject.toml uv.lock CHANGELOG.md
git commit -m "chore(release): bump version to v0.2.0"
git push
```

[`.github/workflows/release.yml`](.github/workflows/release.yml) ardından GitHub Release'i otomatik olarak yayımlar:

- **yeni etiket** → düzenlenmiş CHANGELOG bölümü, GitHub'ın otomatik oluşturduğu notların başına eklenerek `gh release create v0.2.0` çalıştırılır;
- **etiket zaten varsa** (örn. yayından sonra CHANGELOG.md zenginleştirildiyse) → `gh release edit` canlı notları tazeler;
- Actions sekmesindeki **workflow_dispatch** ile elle çalıştırma mümkündür.

Push öncesi kapılar (kök `justfile` tarifeleri - ruff, `pyproject.toml` içinde sürümü sabitlenmiş haliyle CI kapılarını yansıtır):

```bash
uv run just        # tüm bakım tarifelerini listeler (default / test / lint / fmt / check / bump)
uv run just check  # ruff check + ruff format --check + compileall SyntaxWarning kapısı + tam pytest paketi
```

## Lisans

[MIT](LICENSE)
