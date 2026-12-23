# Login TOA melalui akun sekolah ASKA

Mulai arsip hasil 2026, menu **Try Out / TOA** membuka mini app
`dashboard/toa/` pada `/toa/`. Tombol **Buka TOA** di dalamnya memulai alur SSO
yang dijelaskan di bawah. Arsip hasil tetap dapat dibuka ketika server TOA
berhenti; lihat [panduan arsip](../dashboard/toa/README.md).

Sisi penyedia identitas ada di repo ini. Penerima login tersedia di repo
`sofelijo/ANBK_TO`; kedua sisi harus terpasang sebelum integrasi diaktifkan. Domain admin:
`https://admin.sudindikju2.com`; domain TOA: `https://toa.sudindikju2.com`.

## Hasil penelusuran autentikasi lama

- `dashboard/auth.py`: login email/password dan Google, sesi Flask, pemeriksaan
  `account_status` saat login. Bukan endpoint login SSO untuk aplikasi lain.
- `dashboard/pengaturan/routes.py` dan `queries.py`: API publik data sekolah
  dengan API key dan scope `schools:read`. Key ini tidak digunakan untuk login TOA.
- Pengaturan API internal menyimpan konfigurasi integrasi; tidak ditemukan
  endpoint pertukaran identitas lintas aplikasi pada kode yang ditelusuri.

## Konfigurasi admin

Salin nilai dari `deploy/toa-sso.env.example` ke environment deployment. Buat
secret khusus dengan `python -c 'import secrets; print(secrets.token_urlsafe(48))'`.
Simpan nilai yang sama hanya di server admin dan server TOA. Jangan masukkan ke
bundle frontend, URL, log, atau repository. Minimum 32 karakter.

`TOA_SSO_ENABLED=0` secara default. Aktifkan setelah callback TOA tersedia.
Menu TOA tetap terlihat pada pilihan layanan sekolah dan navigasi PANBERSS.
Selama konfigurasi belum siap, menu dinonaktifkan dengan status **Segera tersedia**.
Restart aplikasi setelah mengubah environment. Callback dan URL awal wajib HTTPS,
berasal dari origin yang sama, dan tanpa query/fragment. Tidak perlu berbagi cookie,
password, secret Flask/Laravel, atau akses database antaraplikasi.

Untuk pengujian lokal di komputer yang sama, jalankan ASKA pada
`http://127.0.0.1:5002` dan TOA pada `http://127.0.0.1:8000`. Set environment admin:

```dotenv
TOA_SSO_ENABLED=1
TOA_SSO_ALLOW_LOCAL_HTTP=1
TOA_SSO_ISSUER=http://127.0.0.1:5002
TOA_SSO_START_URL=http://127.0.0.1:8000/auth/sso/admin/redirect
TOA_SSO_REDIRECT_URI=http://127.0.0.1:8000/auth/sso/admin/callback
TOA_SSO_CLIENT_SECRET=<secret-lokal-yang-sama-dengan-TOA>
```

Pada TOA gunakan `APP_ENV=local`, `APP_URL=http://127.0.0.1:8000`,
`ADMIN_SSO_ENABLED=true`, `ADMIN_SSO_ALLOW_LOCAL_HTTP=true`, issuer/callback lokal
yang sama, dan secret yang sesuai. Gunakan `SESSION_COOKIE=toa_session` agar
cookie dua aplikasi pada host yang sama tidak bertabrakan. HTTP lokal hanya
diterima dengan opt-in eksplisit dan seluruh URL pada host loopback
(`127.0.0.1`, `localhost`, atau `::1`); domain production tetap wajib HTTPS.

Tabel `dashboard_toa_sso_codes` ditambahkan oleh `ensure_dashboard_schema()`.
Jika `ASKA_DASHBOARD_AUTO_INIT=0`, jalankan proses schema deployment yang biasa
digunakan sebelum mengaktifkan integrasi. Kode disimpan sebagai SHA-256, kedaluwarsa
dalam 120 detik, dihapus atomik saat ditukar, dan sisa kode kedaluwarsa dibersihkan
saat penerbitan berikutnya. Penyimpanan database mendukung banyak worker.

## Kontrak untuk implementasi Laravel TOA

1. Tombol **Buka TOA** pada arsip hasil mengarah ke `GET /auth/sso/toa` di admin.
   Endpoint ini mengarahkan browser ke
   `https://toa.sudindikju2.com/auth/sso/admin/redirect`.
2. Di endpoint TOA tersebut, buat `state` acak base64url (32–256 karakter) dan
   PKCE `code_verifier` acak (43–128 karakter dari `A-Za-z0-9._~-`). Simpan
   keduanya di sesi browser TOA dengan batas waktu pendek. Buat `code_challenge`
   dari base64url tanpa padding atas SHA-256 verifier. Redirect browser ke:

   ```text
   GET https://admin.sudindikju2.com/auth/sso/toa/authorize
       ?client_id=toa
       &response_type=code
       &redirect_uri=https%3A%2F%2Ftoa.sudindikju2.com%2Fauth%2Fsso%2Fadmin%2Fcallback
       &state=<state>
       &code_challenge=<challenge>
       &code_challenge_method=S256
   ```

   URL-encode semua parameter; baris dipisah di atas hanya untuk keterbacaan.
   Admin meminta login jika sesi belum ada, lalu melanjutkan permintaan tersebut.
   Hanya akun `role=sekolah`, status `approved` (NULL lama dianggap approved),
   dan terhubung ke sekolah dengan NPSN yang dapat menerbitkan kode.
3. Admin redirect ke callback tetap dengan `?code=...&state=...`. TOA wajib
   mencocokkan state dengan sesi menggunakan pembandingan aman, menolak state
   hilang/kedaluwarsa/tidak cocok, lalu menghapus state/verifier dari sesi.
4. Server Laravel menukar kode melalui HTTPS, menggunakan HTTP Basic
   (`username=toa`, password=secret bersama), dengan body form-urlencoded:

   ```text
   POST https://admin.sudindikju2.com/api/sso/toa/token
   Content-Type: application/x-www-form-urlencoded
   Authorization: Basic <base64(toa:secret)>

   grant_type=authorization_code&code=<code>&code_verifier=<verifier>&redirect_uri=<callback-yang-sama>
   ```

   Kirim dari backend dengan timeout dan verifikasi TLS aktif. Jangan kirim
   client secret dari browser. Endpoint ini saja dikecualikan dari CSRF Flask;
   autentikasi server dan PKCE tetap wajib. Token/key API publik tidak diterima.
5. Respons sukses (200):

   ```json
   {
     "issuer": "https://admin.sudindikju2.com",
     "audience": "toa",
     "user": {
       "id": 7,
       "sub": "dashboard:7",
       "name": "Operator Sekolah",
       "email": "operator@example.com",
       "role": "operator"
     },
     "school": {
       "npsn": "00123456", "name": "Sekolah Contoh", "jenjang": "SD",
       "source_id": 10, "active": true, "source_updated_at": "2026-11-29T10:00:00+00:00",
       "subdistrict": "CILINCING", "village": "Semper Barat", "address": "Jalan Sekolah 1",
       "headmaster_name": "Kepala Sekolah Uji", "headmaster_nip": "001234567890123456"
     }
   }
   ```

   Ini pertukaran identitas satu kali, bukan implementasi OAuth/OIDC lengkap;
   tidak ada access token, refresh token, atau endpoint userinfo. TOA wajib
   memvalidasi issuer/audience dan menggunakan identitas hanya dari respons HTTPS
   tersebut. Hubungkan akun dengan pasangan issuer + `user.sub` yang unik;
   pertahankan NPSN sebagai string agar nol awal tidak hilang. Cocokkan sekolah
   berdasarkan NPSN, bukan ID database admin. Buat profil operator otomatis saat
   akses pertama. Jangan menggabungkan akun lama hanya berdasarkan email atau
   meningkatkan peran akun menjadi admin. Tangani bentrok email melalui proses
   pengaitan akun yang diverifikasi. Setelah berhasil, regenerasi sesi Laravel,
   login operator, dan redirect ke dashboard tanpa query kode.

Profil sekolah juga menyertakan status, alamat, kelurahan/kecamatan, RT/RW,
kode pos, koordinat/logo, nama dan NIP kepala sekolah, telepon sekolah/operator,
email/faksimile, jumlah siswa/siswa inklusi/rombel/guru/staf/kursi kosong (termasuk
per kelas), serta website dan kanal media sosial jika tersedia di ASKA.
Metadata dikirim melalui daftar field khusus; pengaturan lain seperti QR buku
tamu tidak disertakan. Field tambahan nullable agar instalasi lama tetap dapat
login. TOA menormalkan kecamatan dan menyinkronkan profil setiap login SSO,
termasuk sekolah yang sudah ada. NIP, RT/RW, dan kode pos tetap berupa string.

Sekolah sumber wajib memiliki `active=TRUE` pada saat penerbitan maupun penukaran
kode. Jika sekolah dinonaktifkan setelah kode diterbitkan, penukaran tetap ditolak
dan kode tidak dapat dipakai ulang. `school.source_id` berisi ID `portal_schools`
ASKA; `school.active` berupa boolean; `school.source_updated_at` berisi
`portal_schools.updated_at` dalam ISO 8601 dengan zona waktu. Waktu sumber berbeda
dari waktu sinkronisasi TOA. Referensi sumber disimpan bersama issuer dan dicatat
pada audit login; pencocokan sekolah tetap menggunakan NPSN. Field baru opsional
untuk kompatibilitas provider lama; terapkan kedua versi aplikasi untuk seluruh
kontrol dan metadata ini. Pemeriksaan berlaku saat login SSO; sesi TOA yang sudah
aktif tidak dicabut secara langsung.

Status error: `400 invalid_grant` untuk kode salah/kedaluwarsa/dipakai ulang,
verifier/callback salah, atau akun/sekolah berubah; `401 invalid_client` untuk
autentikasi server salah; `503 temporarily_unavailable` jika belum aktif.
Authorization browser mengembalikan 400 untuk parameter salah dan 403 untuk
akun yang tidak memenuhi syarat. Jangan log query callback, kode, verifier,
header Authorization, atau respons identitas.

Penonaktifan akun, pergantian peran, dan pergantian sekolah diperiksa kembali
saat pertukaran. Sesi Laravel yang sudah terbit mengikuti kebijakan sesi TOA;
logout bersama dan pencabutan sesi TOA seketika belum tersedia.

## Verifikasi

```sh
venv/bin/python -m unittest dashboard.tests.test_toa_sso -v
TOA_SSO_DB_TEST=1 venv/bin/python -m unittest dashboard.tests.test_toa_sso -v
```

Tes database memakai tabel TEMP pada satu koneksi dan rollback seluruh transaksi,
tanpa mengubah data aplikasi. Tes mencakup pertukaran identitas, replay, expiry,
PKCE, callback, persetujuan akun, sekolah/NPSN, autentikasi server, dan CSRF.
