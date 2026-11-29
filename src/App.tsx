import { useEffect, useMemo, useState } from "react";
import {
  ChartNoAxesCombined,
  Gauge,
  LayoutDashboard,
  Moon,
  Sun,
  Zap,
} from "lucide-react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  fetchDashboard,
  fetchHistory,
  isMeasurement,
  liveSocketUrl,
} from "./api";
import type {
  DashboardPayload,
  EnergyPoint,
  HistoryPeriod,
} from "./types";

type ConnectionState = "connecting" | "live" | "offline";
type Theme = "light" | "dark";
type NavSection = "overview" | "history" | "details";

const DEVICE_STALE_AFTER_MS = 30_000;
const CLOCK_SKEW_TOLERANCE_MS = 15_000;

const PERIODS: { value: HistoryPeriod; label: string }[] = [
  { value: "day", label: "24 jam" },
  { value: "week", label: "7 hari" },
  { value: "month", label: "30 hari" },
];

const voltageFormat = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const decimalFormat = new Intl.NumberFormat("id-ID", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function formatTime(timestamp?: string): string {
  if (!timestamp) return "—";
  return new Intl.DateTimeFormat("id-ID", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    timeZone: "Asia/Jakarta",
  }).format(new Date(timestamp));
}

function isDeviceActive(timestamp: string | undefined, now: Date): boolean {
  if (!timestamp) return false;
  const updatedAt = Date.parse(timestamp);
  const age = now.getTime() - updatedAt;
  return (
    Number.isFinite(updatedAt) &&
    age >= -CLOCK_SKEW_TOLERANCE_MS &&
    age <= DEVICE_STALE_AFTER_MS
  );
}

function formatDate(timestamp: Date): string {
  return new Intl.DateTimeFormat("id-ID", {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "Asia/Jakarta",
  }).format(timestamp);
}

function periodDescription(period: HistoryPeriod): string {
  if (period === "day") return "Konsumsi per jam dan daya rata-rata · 24 jam terakhir";
  if (period === "week") return "Rekap konsumsi harian dan daya rata-rata · 7 hari terakhir";
  return "Rekap konsumsi harian dan daya rata-rata · 30 hari terakhir";
}

function connectionLabel(state: ConnectionState): string {
  if (state === "live") return "Terhubung langsung";
  if (state === "offline") return "Koneksi terputus";
  return "Menghubungkan";
}

interface TooltipEntry {
  dataKey?: string | number;
  name?: string | number;
  value?: number | string;
}

function ChartTooltip({
  active,
  label,
  payload,
}: {
  active?: boolean;
  label?: string | number;
  payload?: TooltipEntry[];
}) {
  if (!active || !payload || payload.length === 0) return null;

  return (
    <div className="chart-tooltip">
      <div className="chart-tooltip-label">{label}</div>
      <div className="chart-tooltip-rows">
        {payload.map((entry) => {
          const isEnergy = entry.dataKey === "consumption_kwh";
          const numeric =
            typeof entry.value === "number" ? entry.value : Number(entry.value);
          const formatted = Number.isFinite(numeric)
            ? `${decimalFormat.format(numeric)} ${isEnergy ? "kWh" : "kW"}`
            : "—";
          return (
            <div className="chart-tooltip-row" key={String(entry.dataKey)}>
              <span className="chart-tooltip-series">
                <i
                  className={
                    isEnergy ? "series-swatch swatch-bar" : "series-swatch swatch-line"
                  }
                />
                {entry.name}
              </span>
              <strong>{formatted}</strong>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function App() {
  const [dashboard, setDashboard] = useState<DashboardPayload | null>(null);
  const [connection, setConnection] = useState<ConnectionState>("connecting");
  const [theme, setTheme] = useState<Theme>(() => {
    const savedTheme = window.localStorage.getItem("pantau-daya-theme");
    if (savedTheme === "light" || savedTheme === "dark") return savedTheme;
    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  });
  const [period, setPeriod] = useState<HistoryPeriod>("day");
  const [history, setHistory] = useState<EnergyPoint[]>([]);
  const [activeSection, setActiveSection] = useState<NavSection>("overview");
  const [selectedTimestamp, setSelectedTimestamp] = useState<string | null>(null);
  const [now, setNow] = useState(() => new Date());

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem("pantau-daya-theme", theme);
    const metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", theme === "dark" ? "#141415" : "#fafafa");
    }
  }, [theme]);

  useEffect(() => {
    let stopped = false;

    const refresh = async () => {
      try {
        const nextDashboard = await fetchDashboard();
        if (stopped) return;
        setDashboard(nextDashboard);
        setConnection("live");
      } catch {
        if (!stopped) setConnection("offline");
      }
    };

    void refresh();
    const refreshTimer = window.setInterval(() => void refresh(), 15_000);
    return () => {
      stopped = true;
      window.clearInterval(refreshTimer);
    };
  }, []);

  useEffect(() => {
    const clockTimer = window.setInterval(() => setNow(new Date()), 1_000);
    return () => window.clearInterval(clockTimer);
  }, []);

  useEffect(() => {
    let stopped = false;
    let socket: WebSocket | undefined;
    let reconnectTimer: number | undefined;

    const connect = () => {
      if (stopped) return;
      socket = new WebSocket(liveSocketUrl());
      socket.onopen = () => setConnection("live");
      socket.onmessage = (event) => {
        try {
          const reading: unknown = JSON.parse(event.data);
          if (!isMeasurement(reading)) return;
          setDashboard((current) =>
            current ? { ...current, latest: reading } : current,
          );
        } catch {
          // Ignore malformed messages and keep the last valid reading.
        }
      };
      socket.onclose = () => {
        if (stopped) return;
        setConnection((current) => (current === "live" ? "offline" : current));
        reconnectTimer = window.setTimeout(connect, 5_000);
      };
      socket.onerror = () => socket?.close();
    };

    connect();
    return () => {
      stopped = true;
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, []);

  useEffect(() => {
    let stopped = false;
    const loadHistory = async () => {
      if (connection === "live") {
        try {
          const result = await fetchHistory(period);
          if (!stopped) {
            setHistory(result.points);
            return;
          }
        } catch {
          // Fall back to the history bundled with the dashboard response.
        }
      }
      if (!stopped) setHistory(dashboard?.series[period] ?? []);
    };

    void loadHistory();
    const refreshTimer =
      connection === "live"
        ? window.setInterval(() => void loadHistory(), 30_000)
        : undefined;
    return () => {
      stopped = true;
      if (refreshTimer) window.clearInterval(refreshTimer);
    };
  }, [connection, dashboard?.series, period]);

  const latest = dashboard?.latest;
  const deviceActive = isDeviceActive(latest?.timestamp, now);
  const formattedDate = useMemo(() => formatDate(now), [now]);
  const energyToday = dashboard?.summary.today_kwh;
  const energyMonth = dashboard?.summary.month_kwh;
  const peakHour = dashboard?.summary.peak_hour;

  const { reversedHistory, periodTotalKwh, peakTimestamp } = useMemo(() => {
    if (history.length === 0) {
      return {
        reversedHistory: [] as EnergyPoint[],
        periodTotalKwh: 0,
        peakTimestamp: null as string | null,
      };
    }
    let total = 0;
    let maxPoint = history[0];
    for (const point of history) {
      total += point.consumption_kwh;
      if (point.consumption_kwh > maxPoint.consumption_kwh) {
        maxPoint = point;
      }
    }
    return {
      reversedHistory: [...history].reverse(),
      periodTotalKwh: total,
      peakTimestamp: maxPoint.timestamp,
    };
  }, [history]);

  const chartColors = useMemo(
    () =>
      theme === "dark"
        ? {
            grid: "rgba(237, 237, 237, 0.08)",
            tick: "#85858b",
            bar: "#2c2c30",
            line: "#60a5fa",
            cursor: "rgba(237, 237, 237, 0.04)",
          }
        : {
            grid: "rgba(23, 23, 23, 0.08)",
            tick: "#6e6e73",
            bar: "#dcdce0",
            line: "#1d4ed8",
            cursor: "rgba(23, 23, 23, 0.04)",
          },
    [theme],
  );

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#top" aria-label="Kelompok 9, beranda">
          <span className="brand-mark" aria-hidden="true">
            <Zap size={16} strokeWidth={1.5} />
          </span>
          <span className="brand-name">Web Dashboard   Kelompok 9</span>
        </a>

        <div className="sidebar-section-label">Navigasi</div>
        <nav className="side-nav" aria-label="Navigasi utama">
          <a
            className={`side-nav-link ${activeSection === "overview" ? "active" : ""}`}
            href="#overview"
            onClick={() => setActiveSection("overview")}
          >
            <span className="nav-icon" aria-hidden="true">
              <LayoutDashboard size={16} strokeWidth={1.5} />
            </span>
            <span>Ringkasan</span>
          </a>
          <a
            className={`side-nav-link ${activeSection === "history" ? "active" : ""}`}
            href="#history"
            onClick={() => setActiveSection("history")}
          >
            <span className="nav-icon" aria-hidden="true">
              <ChartNoAxesCombined size={16} strokeWidth={1.5} />
            </span>
            <span>Konsumsi historis</span>
          </a>
          <a
            className={`side-nav-link ${activeSection === "details" ? "active" : ""}`}
            href="#details"
            onClick={() => setActiveSection("details")}
          >
            <span className="nav-icon" aria-hidden="true">
              <Gauge size={16} strokeWidth={1.5} />
            </span>
            <span>Rincian dan meter</span>
          </a>
        </nav>

        <div className="sidebar-device" aria-label="Status perangkat">
          <div className="sidebar-device-header">
            <span className="sidebar-device-name">Panel utama</span>
            <span className={`status-inline status-${deviceActive ? "live" : "offline"}`}>
              <i className="status-dot" aria-hidden="true" />
              {deviceActive ? "Aktif" : "Tidak aktif"}
            </span>
          </div>
          <span className="sidebar-device-meta">Meter satu fasa · WIB</span>
          <div className="sidebar-device-time">
            <span>Pembaruan</span>
            <span className="mono">{formatTime(latest?.timestamp)}</span>
          </div>
        </div>
      </aside>

      <main className="main-content" id="top">
        <header className="topbar">
          <div className="topbar-left">
            <a className="mobile-brand" href="#top">
              <span className="brand-mark" aria-hidden="true">
                <Zap size={16} strokeWidth={1.5} />
              </span>
              <span className="brand-name">Kelompok 9</span>
            </a>
            <span className="topbar-context">{formattedDate}</span>
          </div>

          <div className="topbar-right">
            <span className={`status-inline status-${connection}`}>
              <i className="status-dot" aria-hidden="true" />
              <span>{connectionLabel(connection)}</span>
              {latest?.timestamp ? (
                <span className="topbar-timestamp mono">
                  · {formatTime(latest.timestamp)} WIB
                </span>
              ) : null}
            </span>
            <button
              aria-label={
                theme === "dark" ? "Gunakan tampilan terang" : "Gunakan tampilan gelap"
              }
              className="theme-toggle"
              onClick={() =>
                setTheme((current) => (current === "dark" ? "light" : "dark"))
              }
              title={
                theme === "dark" ? "Gunakan tampilan terang" : "Gunakan tampilan gelap"
              }
              type="button"
            >
              {theme === "dark" ? (
                <Sun size={16} strokeWidth={1.5} />
              ) : (
                <Moon size={16} strokeWidth={1.5} />
              )}
            </button>
          </div>
        </header>

        <div className="page-content">
          <section className="page-heading" id="overview">
            <div>
              <h1>Panel listrik utama</h1>
              <p>Pembacaan beban langsung dan rekap konsumsi energi satu fasa</p>
            </div>
            <span className="mobile-date">{formattedDate}</span>
          </section>

          <section className="telemetry-panel" aria-label="Pembacaan langsung panel">
            <div className="telemetry-primary">
              <span className="stat-label">Daya aktif saat ini</span>
              <div className="primary-figure-row">
                <strong className="primary-figure mono">
                  {latest ? decimalFormat.format(latest.power_kw) : "—"}
                </strong>
                <span className="figure-unit mono">kW</span>
              </div>
              <span className="stat-meta mono">
                {latest
                  ? `Diperbarui pukul ${formatTime(latest.timestamp)} WIB`
                  : "Menunggu pembacaan dari API"}
              </span>
            </div>

            <div className="telemetry-secondary-grid">
              <div className="telemetry-cell">
                <span className="stat-label">Tegangan</span>
                <div className="cell-figure-row">
                  <strong className="cell-figure mono">
                    {latest ? voltageFormat.format(latest.voltage_v) : "—"}
                  </strong>
                  <span className="figure-unit mono">V</span>
                </div>
                <span className="stat-meta">Tegangan RMS</span>
              </div>

              <div className="telemetry-cell">
                <span className="stat-label">Arus beban</span>
                <div className="cell-figure-row">
                  <strong className="cell-figure mono">
                    {latest ? decimalFormat.format(latest.current_a) : "—"}
                  </strong>
                  <span className="figure-unit mono">A</span>
                </div>
                <span className="stat-meta">Arus saluran utama</span>
              </div>

              <div className="telemetry-cell">
                <span className="stat-label">Faktor daya</span>
                <div className="cell-figure-row">
                  <strong className="cell-figure mono">
                    {latest ? decimalFormat.format(latest.power_factor) : "—"}
                  </strong>
                  <span className="figure-unit mono">PF</span>
                </div>
                <span className="stat-meta">Rasio daya efektif</span>
              </div>
            </div>
          </section>

          <section className="summary-grid" aria-label="Ringkasan akumulasi energi">
            <article className="stat-card">
              <span className="stat-label">Konsumsi hari ini</span>
              <div className="cell-figure-row">
                <strong className="cell-figure mono">
                  {energyToday === undefined ? "—" : decimalFormat.format(energyToday)}
                </strong>
                <span className="figure-unit mono">kWh</span>
              </div>
              <span className="stat-meta">Akumulasi sejak 00:00 WIB</span>
            </article>

            <article className="stat-card">
              <span className="stat-label">Konsumsi bulan ini</span>
              <div className="cell-figure-row">
                <strong className="cell-figure mono">
                  {energyMonth === undefined ? "—" : decimalFormat.format(energyMonth)}
                </strong>
                <span className="figure-unit mono">kWh</span>
              </div>
              <span className="stat-meta">Akumulasi bulan berjalan</span>
            </article>

            <article className="stat-card">
              <span className="stat-label">Jam konsumsi tertinggi</span>
              <div className="cell-figure-row">
                <strong className="cell-figure mono">{peakHour?.label ?? "—"}</strong>
                {peakHour ? <span className="figure-unit mono">WIB</span> : null}
              </div>
              <span className="stat-meta">
                {peakHour
                  ? `${decimalFormat.format(peakHour.consumption_kwh)} kWh pada jam tersebut`
                  : "Menunggu data historis hari ini"}
              </span>
            </article>
          </section>

          <section className="card-panel chart-section" id="history">
            <div className="panel-header">
              <div>
                <h2>Konsumsi historis</h2>
                <p>{periodDescription(period)}</p>
              </div>

              <div className="period-switch" role="group" aria-label="Periode historis">
                {PERIODS.map((option) => (
                  <button
                    className={period === option.value ? "selected" : ""}
                    key={option.value}
                    onClick={() => setPeriod(option.value)}
                    type="button"
                  >
                    {option.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="chart-meta-bar">
              <div className="chart-legend">
                <span>
                  <i className="series-swatch swatch-bar" aria-hidden="true" />
                  Konsumsi energi (kWh)
                </span>
                <span>
                  <i className="series-swatch swatch-line" aria-hidden="true" />
                  Daya rata-rata (kW)
                </span>
              </div>
              <span className="chart-total mono">
                Total periode: {decimalFormat.format(periodTotalKwh)} kWh
              </span>
            </div>

            <div className="main-chart">
              {history.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart
                    data={history}
                    margin={{ top: 8, right: 4, left: -12, bottom: 0 }}
                  >
                    <CartesianGrid
                      stroke={chartColors.grid}
                      vertical={false}
                    />
                    <XAxis
                      axisLine={false}
                      tickLine={false}
                      tick={{
                        fill: chartColors.tick,
                        fontSize: 12,
                        fontFamily: "IBM Plex Mono, monospace",
                      }}
                      dataKey="label"
                      minTickGap={24}
                      dy={4}
                    />
                    <YAxis
                      yAxisId="energy"
                      axisLine={false}
                      tickLine={false}
                      tick={{
                        fill: chartColors.tick,
                        fontSize: 12,
                        fontFamily: "IBM Plex Mono, monospace",
                      }}
                      tickFormatter={(val: number) => decimalFormat.format(val)}
                      width={56}
                    />
                    <YAxis
                      yAxisId="power"
                      orientation="right"
                      axisLine={false}
                      tickLine={false}
                      tick={{
                        fill: chartColors.tick,
                        fontSize: 12,
                        fontFamily: "IBM Plex Mono, monospace",
                      }}
                      tickFormatter={(val: number) => decimalFormat.format(val)}
                      width={48}
                    />
                    <Tooltip
                      content={<ChartTooltip />}
                      cursor={{ fill: chartColors.cursor }}
                    />
                    <Bar
                      yAxisId="energy"
                      dataKey="consumption_kwh"
                      name="Konsumsi energi"
                      fill={chartColors.bar}
                      radius={[4, 4, 0, 0]}
                      maxBarSize={28}
                    />
                    <Line
                      yAxisId="power"
                      dataKey="power_kw"
                      name="Daya rata-rata"
                      type="monotone"
                      stroke={chartColors.line}
                      strokeWidth={2}
                      dot={false}
                      activeDot={{ r: 4, strokeWidth: 0, fill: chartColors.line }}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              ) : (
                <div className="empty-state">
                  <strong>Data historis belum tersedia</strong>
                  <span>Pastikan layanan API aktif untuk memuat grafik konsumsi</span>
                </div>
              )}
            </div>
          </section>

          <section className="bottom-grid" id="details">
            <article className="card-panel table-panel">
              <div className="panel-header compact-header">
                <div>
                  <h2>Rincian pembacaan periode</h2>
                  <p>Urutan terbaru ke terlama untuk rentang waktu terpilih</p>
                </div>
                <span className="panel-count mono">{history.length} titik data</span>
              </div>

              {reversedHistory.length > 0 ? (
                <div className="table-scroll" role="region" aria-label="Tabel rincian konsumsi">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th scope="col">Waktu</th>
                        <th scope="col" className="num-col">Daya rata-rata</th>
                        <th scope="col" className="num-col">Konsumsi</th>
                      </tr>
                    </thead>
                    <tbody>
                      {reversedHistory.map((point) => {
                        const isPeak = point.timestamp === peakTimestamp;
                        const isSelected = point.timestamp === selectedTimestamp;
                        return (
                          <tr
                            key={point.timestamp}
                            aria-selected={isSelected}
                            className={`${isPeak ? "is-peak" : ""} ${isSelected ? "is-selected" : ""}`.trim()}
                            onClick={() =>
                              setSelectedTimestamp((prev) =>
                                prev === point.timestamp ? null : point.timestamp,
                              )
                            }
                            onKeyDown={(event) => {
                              if (event.key === "Enter" || event.key === " ") {
                                event.preventDefault();
                                setSelectedTimestamp((prev) =>
                                  prev === point.timestamp ? null : point.timestamp,
                                );
                              }
                            }}
                            tabIndex={0}
                          >
                            <td className="mono">
                              <span className="row-time-cell">
                                <span>{point.label}</span>
                                {isPeak ? (
                                  <span className="peak-indicator">Tertinggi</span>
                                ) : null}
                              </span>
                            </td>
                            <td className="num-col mono">
                              {decimalFormat.format(point.power_kw)} kW
                            </td>
                            <td className="num-col mono">
                              {decimalFormat.format(point.consumption_kwh)} kWh
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="empty-state compact-empty">
                  <span>Belum ada titik data pada periode ini</span>
                </div>
              )}
            </article>

            <article className="card-panel meter-panel">
              <div className="panel-header compact-header">
                <div>
                  <h2>Meter energi</h2>
                  <p>Akumulasi pembacaan kWh dan status telemetri</p>
                </div>
              </div>

              <div className="meter-total-box">
                <span className="stat-label">Total meter tercatat</span>
                <div className="cell-figure-row">
                  <strong className="cell-figure mono">
                    {latest ? decimalFormat.format(latest.energy_kwh) : "—"}
                  </strong>
                  <span className="figure-unit mono">kWh</span>
                </div>
              </div>

              <dl className="spec-list">
                <div className="spec-row">
                  <dt>Status perangkat</dt>
                  <dd>
                    <span
                      className={`status-inline status-${deviceActive ? "live" : "offline"}`}
                    >
                      <i className="status-dot" aria-hidden="true" />
                      {deviceActive ? "Aktif" : "Tidak aktif"}
                    </span>
                  </dd>
                </div>
                <div className="spec-row">
                  <dt>Kanal pembaruan</dt>
                  <dd className="mono">
                    {connection === "live"
                      ? "WebSocket + REST"
                      : connection === "connecting"
                        ? "Menghubungkan"
                        : "Terputus"}
                  </dd>
                </div>
                <div className="spec-row">
                  <dt>Waktu pembacaan</dt>
                  <dd className="mono">{formatTime(latest?.timestamp)} WIB</dd>
                </div>
                <div className="spec-row">
                  <dt>Batas waktu aktif</dt>
                  <dd className="mono">30 detik</dd>
                </div>
                <div className="spec-row">
                  <dt>Zona waktu</dt>
                  <dd className="mono">WIB (UTC+7)</dd>
                </div>
              </dl>
            </article>
          </section>

          <footer className="page-footer">
            <span>Pantau Daya · Pemantauan konsumsi listrik satu fasa</span>
            <span className="mono">WIB (UTC+7)</span>
          </footer>
        </div>
      </main>
    </div>
  );
}

export default App;
