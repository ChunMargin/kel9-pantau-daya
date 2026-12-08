# ESP32 Modbus TCP Client — Simulator Data `/datasensor`

Firmware ini menghubungkan **ESP32** (`board = esp32dev`) sebagai **Wi-Fi client** dan **Modbus TCP client** yang membangkitkan data kelistrikan satu fasa secara *random walk* sesuai skema endpoint `/datasensor` di repository Pantau Daya, lalu mengirimkannya ke Modbus TCP server (PLC Siemens S7-1500 / PLCSIM / Modbus Slave) setiap detik sekaligus membaca balik register `0..9` untuk verifikasi dan diagnostik.

## Menjalankan

1. Sesuaikan `WIFI_SSID`, `WIFI_PASS`, `local_IP`, dan `IP_ModbusSERVER` di `src/main.cpp` bila diperlukan.
2. Buka folder `firmware esp32/esp32` di PlatformIO dan unggah firmware ke board ESP32.
3. Buka Serial Monitor (`115200` baud) untuk memantau status Wi-Fi, transaksi `WRITE`/`READ` Modbus TCP, verifikasi register, serta pembacaan `/datasensor`.

## Peta Holding Register (`/datasensor`)

Alamat menggunakan offset **0-based** (unsigned 16-bit). Energi kumulatif (`energy_kwh`) menggunakan 32-bit unsigned dalam satuan Wh dengan *high word* lebih dahulu (`reg3` lalu `reg4`).

| Register | Field `/datasensor` | Satuan & Presisi Repo | Rumus Konversi dari Register |
| ---: | :--- | :--- | :--- |
| `0` | `voltage_v` | Tegangan (`V`, 1 desimal) | `reg0 / 10.0` |
| `1` | `current_a` | Arus (`A`, 2 desimal) | `reg1 / 100.0` |
| `2` | `power_kw` | Daya aktif (`kW`, 3 desimal) | `reg2 / 1000.0` (register dalam `W`) |
| `3` | `energy_kwh` (High Word) | Energi (`kWh`, 3 desimal) | `((reg3 << 16) \| reg4) / 1000.0` |
| `4` | `energy_kwh` (Low Word) | Energi (`kWh`, 3 desimal) | Gabungan 32-bit dalam `Wh` |
| `5` | `power_factor` | Faktor daya (`PF`, 3 desimal) | `reg5 / 1000.0` |

`voltage_v`, `current_a`, dan `power_factor` diperbarui setiap siklus dengan *random walk* pada rentang realistis; `power_kw` dihitung secara konsisten dari ketiganya (`V × I × PF`), dan `energy_kwh` dimulai dari `18420.000 kWh` (`BASE_METER_KWH`) serta terus terakumulasi berdasarkan waktu aktual (`millis()`).
