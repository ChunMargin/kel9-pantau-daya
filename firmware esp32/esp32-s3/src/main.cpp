#include <WiFi.h>
#include <ModbusIP_ESP8266.h>
#include <math.h>
#include <stdarg.h>

// ================= PENGATURAN =================
const char* WIFI_SSID = "TP-Link_8E0A";
const char* WIFI_PASS = "yapyapyap";

IPAddress IP_ModbusSERVER(192, 168, 0, 98);   // .98 = PLCSIM, .100 = Modbus Slave di laptop
const uint8_t UNIT_ID = 1;
const int REG = 0;
const int number_REG = 10;

IPAddress local_IP(192, 168, 0, 34);
IPAddress gateway(192, 168, 0, 1);
IPAddress subnet(255, 255, 255, 0);

ModbusIP mbClient;

// ================= DATA DUMMY (/datasensor) =================
// Skema /datasensor di repo:
//   reg0 : voltage_v     -> nilai / 10.0   (V, 1 desimal)
//   reg1 : current_a     -> nilai / 100.0  (A, 2 desimal)
//   reg2 : power_kw      -> nilai / 1000.0 (kW, 3 desimal; register dalam W)
//   reg3 : energy_kwh HI -> 16-bit atas dari energi kumulatif dalam Wh
//   reg4 : energy_kwh LO -> 16-bit bawah; ((reg3 << 16) | reg4) / 1000.0 = kWh (3 desimal)
//   reg5 : power_factor  -> nilai / 1000.0 (PF, 3 desimal)
const int WRITE_REG_COUNT = 6;

float VOLTAGE_V = 222.0f;
float CURRENT_A = 4.60f;
float POWER_FACTOR = 0.950f;
float POWER_KW = 0.970f;
double ENERGY_KWH = 18420.000;   // Mengikuti BASE_METER_KWH pada simulator repo
unsigned long lastEnergyMs = 0;

float randRange(float a, float b) {
  return a + (b - a) * (esp_random() / 4294967295.0f);
}
float clampf(float x, float lo, float hi) {
  return x < lo ? lo : (x > hi ? hi : x);
}

// ================= VARIABEL DEBUG =================
uint16_t res[10];
unsigned long lm1 = 0;
unsigned long cycleNo = 0;
bool wasConnected = false;

const char* NAMA_WRITE_REG[WRITE_REG_COUNT] = {
  "WRITE reg0 (voltage_v)",
  "WRITE reg1 (current_a)",
  "WRITE reg2 (power_kw)",
  "WRITE reg3 (energy_kwh HI)",
  "WRITE reg4 (energy_kwh LO)",
  "WRITE reg5 (power_factor)"
};

uint16_t idW[WRITE_REG_COUNT] = {0};
uint16_t idR = 0;                          // ID transaksi
int resW[WRITE_REG_COUNT] = {-1, -1, -1, -1, -1, -1};
int resR = -1;                             // -1 = belum ada balasan, 999 = gagal masuk antrean

unsigned long cntWrOK = 0, cntWrERR = 0, cntRdOK = 0, cntRdERR = 0;
unsigned long cntConnTry = 0, cntConnOK = 0, cntLost = 0;

// ================= FUNGSI LOG =================
String ts() {
  char b[24];
  unsigned long m = millis();
  snprintf(b, sizeof(b), "[%4lu.%03lu]", m / 1000, m % 1000);
  return String(b);
}

void dbg(const char* fmt, ...) {
  char buf[400];
  va_list args;
  va_start(args, fmt);
  vsnprintf(buf, sizeof(buf), fmt, args);
  va_end(args);
  Serial.print(ts());
  Serial.print(" ");
  Serial.print(buf);
}

const char* namaStatusWiFi(wl_status_t s) {
  switch (s) {
    case WL_IDLE_STATUS:     return "IDLE";
    case WL_NO_SSID_AVAIL:   return "SSID TIDAK DITEMUKAN (cek nama, pastikan 2.4 GHz dan dalam jangkauan)";
    case WL_CONNECTED:       return "TERHUBUNG";
    case WL_CONNECT_FAILED:  return "GAGAL KONEK (biasanya password salah)";
    case WL_CONNECTION_LOST: return "KONEKSI HILANG";
    case WL_DISCONNECTED:    return "TERPUTUS / belum konek";
    default:                 return "STATUS LAIN";
  }
}

const char* alasanPutus(uint8_t r) {
  switch (r) {
    case 2:   return "AUTH_EXPIRE";
    case 8:   return "ASSOC_LEAVE (diputus AP atau ESP)";
    case 15:  return "4WAY_HANDSHAKE_TIMEOUT (password salah atau sinyal buruk)";
    case 200: return "BEACON_TIMEOUT (sinyal hilang)";
    case 201: return "NO_AP_FOUND (SSID tidak ditemukan)";
    case 202: return "AUTH_FAIL (password salah)";
    case 204: return "HANDSHAKE_TIMEOUT";
    case 205: return "CONNECTION_FAIL";
    default:  return "alasan lain";
  }
}

const char* namaKode(uint8_t c) {
  switch (c) {
    case 0x00: return "SUKSES";
    case 0x01: return "ILLEGAL_FUNCTION (fungsi tidak didukung server)";
    case 0x02: return "ILLEGAL_ADDRESS (alamat register di luar jangkauan data server)";
    case 0x03: return "ILLEGAL_VALUE (jumlah atau nilai tidak valid)";
    case 0x04: return "SLAVE_FAILURE (server gagal memproses)";
    case 0x06: return "SLAVE_DEVICE_BUSY (server sibuk)";
    case 0x0A: return "PATH_UNAVAILABLE";
    case 0x0B: return "DEVICE_FAILED_TO_RESPOND";
    case 0xE1: return "GENERAL_FAILURE";
    case 0xE2: return "DATA_MISMATCH";
    case 0xE3: return "UNEXPECTED_RESPONSE (balasan tidak sesuai)";
    case 0xE4: return "TIMEOUT (tidak ada balasan dari server)";
    case 0xE5: return "CONNECTION_LOST (koneksi putus saat transaksi)";
    case 0xE6: return "CANCEL";
    default:   return "KODE TIDAK DIKENAL";
  }
}

void onWiFiEvent(arduino_event_id_t event, arduino_event_info_t info) {
  switch (event) {
    case ARDUINO_EVENT_WIFI_STA_CONNECTED:
      dbg("WiFi: tersambung ke access point\n");
      break;
    case ARDUINO_EVENT_WIFI_STA_GOT_IP:
      dbg("WiFi: dapat IP %s\n", WiFi.localIP().toString().c_str());
      break;
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
      dbg("WiFi: PUTUS, reason=%u (%s)\n", info.wifi_sta_disconnected.reason,
          alasanPutus(info.wifi_sta_disconnected.reason));
      break;
    default:
      break;
  }
}

// ================= CALLBACK MODBUS =================
bool cbDone(Modbus::ResultCode event, uint16_t trId, void* data) {
  uint8_t c = (uint8_t)event;
  const char* nama = "transaksi lain / telat";

  bool matchedWrite = false;
  for (int i = 0; i < WRITE_REG_COUNT; i++) {
    if (trId != 0 && trId == idW[i]) {
      nama = NAMA_WRITE_REG[i];
      resW[i] = c;
      if (c == 0) cntWrOK++; else cntWrERR++;
      matchedWrite = true;
      break;
    }
  }

  if (!matchedWrite && trId != 0 && trId == idR) {
    nama = "READ reg0..9";
    resR = c;
    if (c == 0) cntRdOK++; else cntRdERR++;
  }

  if (c == 0x00) dbg("  BALASAN %s : SUKSES (trId=%u)\n", nama, trId);
  else           dbg("  BALASAN %s : GAGAL kode 0x%02X = %s (trId=%u)\n", nama, c, namaKode(c), trId);
  return true;
}

void tunggu(unsigned long ms) {
  unsigned long t0 = millis();
  while (millis() - t0 < ms) { mbClient.task(); delay(5); }
}

bool semuaBalasanMasuk() {
  for (int i = 0; i < WRITE_REG_COUNT; i++) {
    if (resW[i] < 0) return false;
  }
  return resR >= 0;
}

// ================= KIRIM + BACA + DIAGNOSA =================
void kirimDanBaca(const uint16_t txRegs[WRITE_REG_COUNT]) {
  for (int i = 0; i < WRITE_REG_COUNT; i++) {
    idW[i] = 0;
    resW[i] = -1;
  }
  idR = 0;
  resR = -1;
  const char* ketGagal = " !! GAGAL masuk antrean";

  for (int i = 0; i < WRITE_REG_COUNT; i++) {
    idW[i] = mbClient.writeHreg(IP_ModbusSERVER, i, txRegs[i], cbDone, UNIT_ID);
    if (idW[i] == 0) resW[i] = 999;
    dbg("  KIRIM %s = %u (trId=%u)%s\n", NAMA_WRITE_REG[i], txRegs[i], idW[i], idW[i] ? "" : ketGagal);
    tunggu(30);
  }

  idR = mbClient.readHreg(IP_ModbusSERVER, REG, res, number_REG, cbDone, UNIT_ID);
  if (idR == 0) resR = 999;
  dbg("  KIRIM READ reg%d..%d (trId=%u)%s\n", REG, REG + number_REG - 1, idR, idR ? "" : ketGagal);

  // tunggu semua balasan (maks 1,5 detik)
  unsigned long t0 = millis();
  while (!semuaBalasanMasuk() && millis() - t0 < 1500) { mbClient.task(); delay(5); }
  dbg("  waktu tunggu balasan: %lu ms\n", millis() - t0);

  bool adaTimeout = false;
  bool adaGagalAntre = false;
  bool semuaSukses = true;

  for (int i = 0; i < WRITE_REG_COUNT; i++) {
    if (resW[i] < 0) {
      dbg("  !! %s TIDAK ADA BALASAN\n", NAMA_WRITE_REG[i]);
      adaTimeout = true;
    }
    if (resW[i] == 999) adaGagalAntre = true;
    if (resW[i] != 0) semuaSukses = false;
  }
  if (resR < 0) {
    dbg("  !! READ TIDAK ADA BALASAN\n");
    adaTimeout = true;
  }
  if (resR == 999) adaGagalAntre = true;
  if (resR != 0) semuaSukses = false;

  if (resR == 0) {
    Serial.print(ts());
    Serial.print("  isi register server 0..9 : ");
    for (int j = 0; j < number_REG; j++) {
      Serial.print(res[j]);
      if (j < number_REG - 1) Serial.print("-");
    }
    Serial.println();

    for (int i = 0; i < WRITE_REG_COUNT; i++) {
      dbg("  verifikasi reg%d: server=%u, ditulis=%u : %s\n",
          i, res[i], txRegs[i], res[i] == txRegs[i] ? "COCOK" : "BEDA");
    }

    uint32_t srvEnergyWh = ((uint32_t)res[3] << 16) | (uint32_t)res[4];
    dbg("  baca /datasensor server: voltage_v=%.1f V | current_a=%.2f A | power_kw=%.3f kW | energy_kwh=%.3f kWh | power_factor=%.3f\n",
        res[0] / 10.0f, res[1] / 100.0f, res[2] / 1000.0f, srvEnergyWh / 1000.0, res[5] / 1000.0f);
  }

  if (semuaSukses) {
    dbg("DIAGNOSA: komunikasi Modbus OK\n");
  } else if (adaTimeout) {
    dbg("DIAGNOSA: TCP tersambung tapi server TIDAK membalas Modbus. Cek MB_SERVER/Modbus Slave aktif, port 502, dan pemanggilan MB_SERVER tiap siklus.\n");
  } else if (adaGagalAntre) {
    dbg("DIAGNOSA: permintaan tidak masuk antrean (koneksi belum siap).\n");
  } else {
    dbg("DIAGNOSA: server membalas dengan KODE ERROR, lihat baris BALASAN yang GAGAL di atas.\n");
  }
}

// ================= RINGKASAN =================
void ringkas() {
  dbg("RINGKAS | uptime %lus | WiFi %s RSSI %d dBm | TCP %s | tulis OK/GAGAL %lu/%lu | baca OK/GAGAL %lu/%lu | konek dicoba %lu, sukses %lu, putus %lu | heap %u B\n",
      millis() / 1000,
      WiFi.status() == WL_CONNECTED ? "OK" : "TIDAK",
      WiFi.status() == WL_CONNECTED ? WiFi.RSSI() : 0,
      mbClient.isConnected(IP_ModbusSERVER) ? "TERHUBUNG" : "BELUM",
      cntWrOK, cntWrERR, cntRdOK, cntRdERR,
      cntConnTry, cntConnOK, cntLost,
      (unsigned int)ESP.getFreeHeap());
}

// ================= SETUP =================
void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println();
  Serial.println("========== DEBUG ESP32 - Modbus TCP Client (/datasensor) ==========");
  Serial.printf("Chip: %s rev %d | CPU %u MHz | Flash %u KB\n",
                ESP.getChipModel(), (int)ESP.getChipRevision(),
                (unsigned int)ESP.getCpuFreqMHz(), (unsigned int)(ESP.getFlashChipSize() / 1024));
  Serial.printf("Target Modbus : %s port 502, Unit ID %u\n", IP_ModbusSERVER.toString().c_str(), UNIT_ID);
  Serial.printf("IP ESP32 statis: %s | gateway %s | subnet %s\n",
                local_IP.toString().c_str(), gateway.toString().c_str(), subnet.toString().c_str());

  bool sama = ((uint32_t)local_IP & (uint32_t)subnet) == ((uint32_t)IP_ModbusSERVER & (uint32_t)subnet);
  if (sama) Serial.println("Cek subnet    : ESP32 dan target SATU subnet (OK)");
  else      Serial.println("Cek subnet    : PERINGATAN, ESP32 dan target BEDA subnet! Koneksi tidak akan jalan.");

  WiFi.onEvent(onWiFiEvent);
  WiFi.mode(WIFI_STA);
  Serial.printf("MAC ESP32     : %s\n", WiFi.macAddress().c_str());

  if (!WiFi.config(local_IP, gateway, subnet)) dbg("GAGAL memasang IP statis\n");
  else                                         dbg("IP statis diterapkan\n");

  dbg("Menghubungkan ke SSID \"%s\" ...\n", WIFI_SSID);
  WiFi.begin(WIFI_SSID, WIFI_PASS);

  unsigned long t0 = millis();
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
    if (millis() - t0 > 20000) {
      Serial.println();
      dbg("Belum konek setelah 20 detik. Status: %s\n", namaStatusWiFi(WiFi.status()));
      WiFi.disconnect();
      delay(200);
      WiFi.begin(WIFI_SSID, WIFI_PASS);
      t0 = millis();
    }
  }
  Serial.println();
  dbg("WiFi TERHUBUNG | IP %s | gateway %s | RSSI %d dBm | channel %d\n",
      WiFi.localIP().toString().c_str(), WiFi.gatewayIP().toString().c_str(), WiFi.RSSI(), WiFi.channel());

  mbClient.client();
  lastEnergyMs = millis();
  dbg("Modbus client aktif. Mulai siklus pengiriman data /datasensor.\n");
}

// ================= LOOP =================
void loop() {
  mbClient.task();
  if (lm1 < millis()) {
    lm1 = millis() + 1000;
    cycleNo++;

    Serial.println("----------------------------------------------------");
    dbg("SIKLUS #%lu\n", cycleNo);

    // Data dummy random walk sesuai skema /datasensor di repo
    unsigned long nowMs = millis();
    unsigned long dtMs = (lastEnergyMs == 0) ? 1000UL : (nowMs - lastEnergyMs);
    lastEnergyMs = nowMs;

    VOLTAGE_V    = clampf(VOLTAGE_V    + randRange(-0.50f,  0.50f),  215.0f, 228.0f);
    CURRENT_A    = clampf(CURRENT_A    + randRange(-0.20f,  0.20f),  1.20f,  14.50f);
    POWER_FACTOR = clampf(POWER_FACTOR + randRange(-0.006f, 0.006f), 0.880f, 0.990f);

    uint16_t VOLT_REG = (uint16_t)lroundf(VOLTAGE_V * 10.0f);
    uint16_t AMP_REG  = (uint16_t)lroundf(CURRENT_A * 100.0f);
    uint16_t PF_REG   = (uint16_t)lroundf(POWER_FACTOR * 1000.0f);

    float voltVal = VOLT_REG / 10.0f;
    float ampVal  = AMP_REG / 100.0f;
    float pfVal   = PF_REG / 1000.0f;

    uint16_t POWER_W_REG = (uint16_t)lroundf(voltVal * ampVal * pfVal);
    POWER_KW = POWER_W_REG / 1000.0f;

    ENERGY_KWH += (double)POWER_KW * ((double)dtMs / 3600000.0);
    uint32_t ENERGY_WH     = (uint32_t)llround(ENERGY_KWH * 1000.0);
    uint16_t ENERGY_HI_REG = (uint16_t)((ENERGY_WH >> 16) & 0xFFFF);
    uint16_t ENERGY_LO_REG = (uint16_t)(ENERGY_WH & 0xFFFF);
    double energyKwhVal    = (double)ENERGY_WH / 1000.0;

    uint16_t txRegs[WRITE_REG_COUNT] = {
      VOLT_REG,
      AMP_REG,
      POWER_W_REG,
      ENERGY_HI_REG,
      ENERGY_LO_REG,
      PF_REG
    };

    dbg("Data /datasensor: voltage_v=%.1f V (reg0=%u) | current_a=%.2f A (reg1=%u) | power_kw=%.3f kW (reg2=%u W) | energy_kwh=%.3f kWh (reg3=%u, reg4=%u) | power_factor=%.3f (reg5=%u)\n",
        voltVal, VOLT_REG, ampVal, AMP_REG, POWER_KW, POWER_W_REG, energyKwhVal, ENERGY_HI_REG, ENERGY_LO_REG, pfVal, PF_REG);

    if (WiFi.status() != WL_CONNECTED) {
      dbg("WiFi TIDAK terhubung: %s\n", namaStatusWiFi(WiFi.status()));
      ringkas();
      return;
    }

    if (mbClient.isConnected(IP_ModbusSERVER)) {
      if (!wasConnected) {
        wasConnected = true;
        cntConnOK++;
        dbg("TCP TERHUBUNG ke %s:502\n", IP_ModbusSERVER.toString().c_str());
      }
      kirimDanBaca(txRegs);
    } else {
      if (wasConnected) {
        wasConnected = false;
        cntLost++;
        dbg("KONEKSI TERPUTUS dari server (server menutup koneksi atau jaringan hilang)\n");
      }
      cntConnTry++;
      dbg("Belum terhubung. Mencoba konek TCP ke %s:502 (percobaan ke-%lu) ...\n",
          IP_ModbusSERVER.toString().c_str(), cntConnTry);
      unsigned long t0 = millis();
      bool ok = mbClient.connect(IP_ModbusSERVER);
      unsigned long dt = millis() - t0;

      if (ok) {
        dbg("connect() BERHASIL dalam %lu ms. Data dikirim pada siklus berikutnya.\n", dt);
      } else if (dt < 1500) {
        dbg("connect() GAGAL cepat (%lu ms). Biasanya DITOLAK atau tidak ada rute: IP salah, port 502 tidak listen (MB_SERVER belum aktif), atau koneksi diblokir.\n", dt);
      } else {
        dbg("connect() GAGAL setelah %lu ms (TIMEOUT). Tidak ada jawaban sama sekali: beda jaringan, firewall, adapter virtual PLCSIM, atau IP tidak ada.\n", dt);
      }
    }
    ringkas();
  }
}
