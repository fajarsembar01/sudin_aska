# Arsip hasil TOA di ASKA

Mini app ini memberi akun sekolah akses baca dan unduh ke hasil TOA milik NPSN-nya. SSO ke aplikasi TOA tetap tersedia melalui tombol **Buka TOA**. Tombol memeriksa `/up` pada server TOA; mulai 29 Desember 2026 (WIB), jika server tidak dapat diakses, portal menampilkan pesan penghentian sementara. Pembahasan untuk dua paket pada arsip 23 Desember 2026 sudah dirilis di TOA.

Rekap menampilkan skor dan persentase (`skor / skor maksimum × 100`), dapat diurutkan lewat judul kolom, dan unduhan Excel memuat persentase yang sama. Navbar pada halaman mini app TOA hanya menampilkan **Hasil Nilai** dan **Buka TOA**; menu PANBERSS tetap ada pada halaman PANBERSS.

Kartu ringkasan menampilkan jumlah siswa unik, jumlah pengerjaan selesai, rata-rata nilai, persentase tertinggi dan terendah, serta jumlah paket. Semua angka dan unduhan Excel mengikuti filter paket serta pencarian yang sedang aktif.

Rincian memakai snapshot soal TOA. Stimulus yang diawali `<!--toa-rich-->` dirender sebagai HTML terbatas setelah sanitasi, mengikuti format editor TOA. Teks stimulus biasa tetap di-escape. Gambar, pilihan yang dipilih, kunci, dan pembahasan ditampilkan di panel terpisah.

## Data

Arsip dibuat dari backup PostgreSQL TOA 23 Desember 2026. `dashboard_toa_results` menyimpan satu baris per pengerjaan dengan detail soal, jawaban siswa, kunci, dan pembahasan terkompresi. Kunci akses halaman adalah NPSN akun sekolah ASKA; ID pengerjaan tidak pernah memberi akses lintas sekolah. Media soal berasal dari `storage/app/public` pada backup TOA dan ditempatkan di `data/toa/public` (diabaikan Git). Hasil yang masuk ke TOA **setelah** backup tersebut perlu diimpor lagi dari backup yang lebih baru sebelum server TOA ditutup.

Di komputer pembuat arsip, berkas siap salin berada di `data/toa/`:

- `toa-results-2026-12-23.dump`: dump PostgreSQL tabel hasil untuk portal;
- `toa-media-2026-12-23.tar.gz`: gambar publik soal dan pembahasan;
- `SHA256SUMS`: checksum kedua berkas.

Ketiganya memuat data siswa atau materi ujian. Jaga akses dan jangan commit ke Git.

## Memasang di server portal

1. Backup database portal ASKA dan pastikan ruang kosong minimal 1 GB untuk arsip, indeks, dan proses restore. Deploy kode dari Git sesuai prosedur portal. Jangan menyalin source dari workspace lokal ke server.
2. Jalankan inisialisasi skema `ensure_dashboard_schema()` jika `ASKA_DASHBOARD_AUTO_INIT=0`. Tabel `dashboard_toa_results` akan dibuat tanpa mengubah data portal lama.
3. Salin tiga berkas data di atas melalui kanal aman ke direktori sementara berizin `700` pada server. Jalankan `shasum -a 256 -c SHA256SUMS` (atau `sha256sum -c SHA256SUMS` di Linux).
4. Pulihkan data ke database portal yang sesuai. Untuk pemasangan pertama ketika tabel masih kosong:

   ```bash
   pg_restore --exit-on-error --data-only --no-owner --no-acl -d <database_portal> toa-results-2026-12-23.dump
   mkdir -p /opt/aska/data/toa
   tar -xzf toa-media-2026-12-23.tar.gz -C /opt/aska/data/toa
   ```

   Set `TOA_ARCHIVE_MEDIA_DIR=/opt/aska/data/toa` jika lokasi repo portal berbeda. Berikan izin baca media kepada proses aplikasi. Verifikasi `SELECT count(*) FROM dashboard_toa_results` menghasilkan **17677**, dan uji akun dua sekolah berbeda.

5. Pastikan link menu TOA membuka arsip, unduhan Excel dapat dibuka, gambar muncul, serta tombol menuju TOA bekerja ketika server aktif. Setelah server berhenti, tombol harus menampilkan pesan tanpa menghilangkan akses hasil.

Untuk memperbarui arsip secara idempoten dari database TOA yang dipulihkan, set `TOA_ARCHIVE_SOURCE_DSN` ke database sumber dan variabel `DB_*` ke database portal, lalu jalankan `python -m dashboard.toa.import_results`. Jangan arahkan sumber ke database TOA yang masih berubah saat impor berjalan.
