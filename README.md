# Restart Control DPD / DCP

Aplikasi desktop Windows (Tkinter) untuk mengirim perintah restart ke zona-zona DPD, DCP, dan REOPEN DPD. Daftar zona dan IP target diambil dari database MySQL. Di panel kanan, aplikasi dapat menampilkan jendela UltraVNC (View Only) yang ditempel (embed) langsung ke dalam aplikasi.

## Fitur

- Daftar zona otomatis dari tabel `tbl_restart` (kolom `zona`, `tipe`, `ip_target`).
- Tiga tab tipe: **RESTART** (STANDARD), **DCP** (P_MAP), dan **REOPEN DPD** (REOPEN).
- Klik kiri pada kartu zona: membuka UltraVNC View Only di panel kanan (embedded), lalu mengirim perintah ke IP target.
- Klik kanan pada kartu zona: membuka UltraVNC Full Control di jendela terpisah.
- Input cepat (Quick Command) dengan fokus keyboard otomatis.
- Pengaturan database, path UltraVNC, daftar zona manual, serta export/import pengaturan.
- Bisa dijalankan sebagai script Python atau dibundel menjadi `.exe` (PyInstaller). Pengaturan disimpan di folder aplikasi (portabel).

## Persyaratan

- Windows 10 / 11
- Python 3.8 atau lebih baru (jika dijalankan sebagai script)
- Paket Python:
  ```bash
  pip install pymysql
  ```
  `tkinter` sudah termasuk dalam instalasi Python standar di Windows.
- UltraVNC (`vncviewer.exe`) untuk fitur VNC.
- Akses ke server MySQL yang berisi tabel `tbl_restart`.

## Struktur Tabel Database

```sql
CREATE TABLE tbl_restart (
    zona      VARCHAR(10),
    tipe      VARCHAR(20),   -- STANDARD, P_MAP, atau REOPEN
    ip_target VARCHAR(45)
);
```

## Cara Menjalankan

1. Clone atau unduh repositori ini.
2. Jalankan:
   ```bash
   python restart_win.py
   ```
3. Buka **Setting**, lalu isi koneksi database.
4. Di tab **UltraVNC**, atur lokasi `vncviewer.exe`. Klik **Auto Detect** jika file ada di lokasi umum, atau **Browse** untuk memilih manual.
5. Simpan pengaturan. Daftar zona akan dimuat otomatis.

## Cara Menggunakan

- Pilih tab tipe (RESTART, DCP, atau REOPEN DPD).
- Klik kiri kartu zona untuk melihat layar zona di panel kanan dan mengirim perintah.
- Klik kanan kartu zona untuk membuka UltraVNC Full Control di jendela terpisah.
- Atau ketik perintah di kolom Quick Command lalu tekan Enter.

## Konfigurasi di Kode

Beberapa nilai bisa diubah di bagian atas `restart_win.py`:

| Konstanta | Default | Keterangan |
|---|---|---|
| `CLIENT_PORT` | `5005` | Port pengiriman perintah ke target |
| `SOCKET_TIMEOUT` | `2` | Timeout socket (detik) |
| `DB_TIMEOUT` | `5` | Timeout koneksi database (detik) |
| `CONFIRM_BEFORE_SEND` | `False` | Tampilkan konfirmasi sebelum perintah dikirim |
| `VNC_DEBUG` | `False` | Tulis kandidat jendela VNC ke `vnc_debug.log` untuk diagnosa |

## Troubleshooting

**Jendela VNC terbuka di luar panel, atau dialog "Connecting..." muncul terpisah.**
Versi terbaru sudah memilih jendela sesi dan mengabaikan dialog Connecting. Jika masih terjadi, ubah `VNC_DEBUG = True`, jalankan ulang aplikasi, lalu periksa file `vnc_debug.log` di folder aplikasi. File ini berisi judul dan ukuran setiap jendela yang terdeteksi.

**Status "Jendela sesi VNC tidak ditemukan".**
Periksa IP target, password VNC, dan apakah host aktif. Pastikan juga path `vncviewer.exe` sudah benar.

**Daftar zona kosong.**
Periksa koneksi database di Setting, dan pastikan tabel `tbl_restart` berisi data dengan `tipe` yang sesuai.

**UltraVNC tidak ditemukan.**
Atur path di Setting → UltraVNC, atau letakkan `vncviewer.exe` di folder yang sama dengan aplikasi.

## Catatan

Embedding jendela VNC menggunakan Win32 API (`SetParent`), sehingga fitur ini hanya berjalan di Windows.

## Membuat File EXE (opsional)

```bash
pip install pyinstaller
pyinstaller --onefile --windowed restart_win.py
```

Jika ada file ikon, tambahkan opsi `--icon` dan `--add-data` sesuai kebutuhan.

# PENTING!!!

Restart DPD dan DCP untuk windows yang digunakan pada komputer admin support
Untuk di DPD dan DCP jalankan program client yang bisa diambil di https://github.com/makassardcg030-sketch/ClientRestart
setting di client:
  klik kanan di tray kanan bawah (lingkaran hijau)
  tentukan file PGDCNewPicking.exe lalu save agar close program bisa bekerja
  lakukan hal yang sama untuk DCP
Jika ada error saat jalankan program, cari sendiri solusinya karena di sini sudah work
kecuali alurnya yang tidak sesuai, bisa info ke Kami support dc Mks
