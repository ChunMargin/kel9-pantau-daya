# ESP32-S3 Modbus TCP simulator

Firmware ini menghubungkan ESP32-S3 sebagai **Wi-Fi client** ke jaringan
`TP-Link_8E0A`, lalu menjalankan **Modbus TCP server** dengan register
pengukuran simulasi yang diperbarui setiap detik. Tidak diperlukan sensor atau
library Modbus tambahan.

## Menjalankan

1. Isi password jaringan pada konstanta `WIFI_PASSWORD` di `src/main.cpp`.
2. Buka folder `firmware esp32/esp32-s3` di PlatformIO dan unggah firmware ke
   board ESP32-S3 DevKitM-1.
3. Hubungkan komputer atau Modbus client ke jaringan Wi-Fi yang sama. Alamat IP
   ESP32 ditampilkan pada Serial Monitor setelah berhasil terhubung.
4. Hubungkan Modbus TCP client ke alamat IP ESP32 tersebut, port `502`, Unit ID
   `1`.
5. Baca holding register (function code `03`) atau input register
   (function code `04`), mulai dari alamat `0`.

SSID jaringan ditetapkan pada konstanta `WIFI_SSID` dan password dapat diisi
pada `WIFI_PASSWORD` di `src/main.cpp`.

## Peta register

Alamat menggunakan offset **0-based**. Nilai register adalah unsigned 16-bit;
energi 32-bit disusun dengan word tinggi lebih dahulu.

| Alamat | Data | Skala / format |
| ---: | --- | --- |
| 0 | Tegangan | Nilai register / 10 = V |
| 1 | Arus | Nilai register / 100 = A |
| 2 | Daya aktif | W |
| 3 | Energi, word tinggi | Gabungkan dengan register 4 |
| 4 | Energi, word rendah | Gabungan register 3-4 / 1000 = kWh |
| 5 | Faktor daya | Nilai register / 1000 |

Tegangan, arus, dan faktor daya diacak pada rentang yang realistis; daya
dihitung dari ketiganya. Energi dimulai dari 125 kWh dan terus bertambah
berdasarkan daya yang disimulasikan.

Server ini hanya melayani pembacaan function code `03` dan `04`; permintaan
lainnya menerima respons exception Modbus.
