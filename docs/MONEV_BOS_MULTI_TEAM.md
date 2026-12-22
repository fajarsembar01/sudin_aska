# Penugasan beberapa tim pada satu sekolah

Halaman `/monev-bos/admin/teams` mendukung beberapa tim untuk sekolah dan periode
yang sama. Setiap penugasan unik berdasarkan `(team_id, school_id, period_id)`.
Menambahkan tim kedua mempertahankan penugasan tim pertama.

Database lama dapat masih memiliki constraint/index unik `(school_id, period_id)`.
Migrasi sebelumnya hanya mencoba satu nama constraint dan memakai perintah
`ALTER TABLE ... DROP INDEX` yang tidak valid di PostgreSQL. Migrasi 065
menghapus pembatas lama berdasarkan kolomnya, termasuk nama constraint bawaan
PostgreSQL. Data penugasan yang sudah ada tetap tersimpan.

Jalankan dari direktori proyek di server dengan konfigurasi database deployment:

```sh
./venv/bin/python scripts/run_monev_multi_team_migration.py
```

Migrasi berjalan dalam satu transaksi, boleh dijalankan ulang, dan membatasi
waktu menunggu lock hingga 10 detik. Jika gagal memperoleh lock, ulangi ketika
aktivitas database lebih rendah. Kegagalan mengembalikan exit code nonzero.

Workflow **Deploy Runtime ASKA** mengirim SQL dan runner tersebut, lalu menjalankan
migrasi sebelum me-restart dashboard, termasuk saat `ASKA_DASHBOARD_AUTO_INIT=0`.
Jika auto-init aktif, inisialisasi schema juga menggunakan SQL yang sama.

Verifikasi dengan menambahkan sekolah X ke tim A dan tim B pada periode yang
sama. Kedua tim harus tetap terlihat di halaman admin dan dapat mengakses
laporan sekolah tersebut. Menambahkan tim yang sama kembali tidak membuat
penugasan duplikat. Melepas satu penugasan mempertahankan penugasan tim lainnya.
