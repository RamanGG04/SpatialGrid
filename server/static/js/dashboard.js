/**
 * SpatialGrid — Command Center WebSocket Client & Visualizations
 */

(function () {
    "use strict";

    const MAX_SERIES_POINTS = 60;
    let ws = null;
    let reconnectDelay = 1000;
    let tsChart = null;
    let heatmapInitialized = false;

    const timeLabels = [];
    const rssiSeries = [];
    const occupancySeries = [];

    // ── Helpers ──────────────────────────────────────────────────────
    function getAuthHeaders() {
        const token = localStorage.getItem("access_token");
        return token ? { Authorization: `Bearer ${token}` } : {};
    }

    function formatTime(iso) {
        if (!iso) return "—";
        const d = new Date(iso);
        if (isNaN(d.getTime())) return "—";
        return d.toLocaleTimeString([], { hour12: false });
    }

    // ── Initialize Chart.js Time-Series ──────────────────────────────
    function initTimeSeriesChart() {
        const ctx = document.getElementById("timeseries-chart");
        if (!ctx || typeof Chart === "undefined") return;

        tsChart = new Chart(ctx, {
            type: "line",
            data: {
                labels: timeLabels,
                datasets: [
                    {
                        label: "Mean RSSI (dBm)",
                        data: rssiSeries,
                        yAxisID: "yRssi",
                        borderColor: "#00f0ff",
                        backgroundColor: "rgba(0, 240, 255, 0.12)",
                        borderWidth: 2,
                        tension: 0.3,
                        pointRadius: 1.5,
                        fill: true,
                    },
                    {
                        label: "Estimated Occupancy",
                        data: occupancySeries,
                        yAxisID: "yOcc",
                        borderColor: "#00ff88",
                        backgroundColor: "rgba(0, 255, 136, 0.1)",
                        borderWidth: 2,
                        tension: 0.25,
                        pointRadius: 2,
                        stepped: false,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: false,
                interaction: { mode: "index", intersect: false },
                plugins: {
                    legend: {
                        labels: { color: "#e0e6ed" },
                    },
                },
                scales: {
                    x: {
                        ticks: { color: "#7f8fa6", maxTicksLimit: 8 },
                        grid: { color: "rgba(255,255,255,0.05)" },
                    },
                    yRssi: {
                        type: "linear",
                        position: "left",
                        title: { display: true, text: "RSSI (dBm)", color: "#00f0ff" },
                        ticks: { color: "#00f0ff" },
                        grid: { color: "rgba(0, 240, 255, 0.08)" },
                        suggestedMin: -85,
                        suggestedMax: -30,
                    },
                    yOcc: {
                        type: "linear",
                        position: "right",
                        title: { display: true, text: "People", color: "#00ff88" },
                        ticks: { color: "#00ff88", stepSize: 1 },
                        grid: { drawOnChartArea: false },
                        min: 0,
                        suggestedMax: 6,
                    },
                },
            },
        });
    }

    // ── Update 2D Spatial Heatmap (Plotly.js) ────────────────────────
    function updateHeatmap(heatmap, zones) {
        const plotEl = document.getElementById("heatmap-plot");
        if (!plotEl || typeof Plotly === "undefined") return;

        const zData = heatmap && heatmap.length ? heatmap : Array.from({ length: 10 }, () => Array(10).fill(0));
        const annotations = (zones || []).map((z) => ({
            x: z.x,
            y: z.y,
            text: `${z.zone_id} (${z.estimated_count})`,
            showarrow: false,
            font: { color: "#ffffff", size: 11, family: "Consolas, monospace" },
            bgcolor: "rgba(10, 14, 23, 0.75)",
            bordercolor: z.presence ? "#00ff88" : "#00f0ff",
            borderwidth: 1,
            borderpad: 3,
        }));

        const trace = {
            z: zData,
            type: "contour",
            colorscale: [
                [0.0, "#0a0e17"],
                [0.25, "#0d3b66"],
                [0.5, "#00b4d8"],
                [0.75, "#00ff88"],
                [1.0, "#ff3366"],
            ],
            zmin: 0,
            zmax: 1,
            contours: { coloring: "heatmap" },
            colorbar: {
                title: "Density",
                tickfont: { color: "#e0e6ed" },
                titlefont: { color: "#e0e6ed" },
            },
        };

        const layout = {
            paper_bgcolor: "rgba(0,0,0,0)",
            plot_bgcolor: "rgba(0,0,0,0)",
            margin: { t: 15, r: 20, b: 35, l: 40 },
            xaxis: {
                title: "Room X (m)",
                color: "#7f8fa6",
                range: [0, 9],
                gridcolor: "rgba(255,255,255,0.06)",
            },
            yaxis: {
                title: "Room Y (m)",
                color: "#7f8fa6",
                range: [0, 9],
                gridcolor: "rgba(255,255,255,0.06)",
            },
            annotations: annotations,
        };

        if (!heatmapInitialized) {
            Plotly.newPlot(plotEl, [trace], layout, { responsive: true, displayModeBar: false });
            heatmapInitialized = true;
        } else {
            Plotly.react(plotEl, [trace], layout, { responsive: true, displayModeBar: false });
        }
    }

    // ── Update Dashboard DOM from State ──────────────────────────────
    function renderDashboardState(state) {
        if (!state) return;

        const zones = state.zones || [];
        const totalOcc = state.total_occupancy || 0;
        const anyOccupied = zones.some((z) => z.presence);

        // Security banner
        const banner = document.getElementById("security-banner");
        const secToggle = document.getElementById("toggle-security");
        if (banner) {
            banner.style.display = state.armed ? "block" : "none";
        }
        if (secToggle) {
            secToggle.checked = !!state.armed;
        }

        // KPI: Room Status
        const roomStatusEl = document.getElementById("kpi-room-status");
        if (roomStatusEl) {
            roomStatusEl.innerHTML = anyOccupied
                ? '<span class="badge badge-green">OCCUPIED</span>'
                : '<span class="badge badge-cyan">EMPTY</span>';
        }

        // KPI: People Count
        const countEl = document.getElementById("kpi-people-count");
        if (countEl) countEl.textContent = totalOcc;

        // KPI: Connected Sensors & Sensor Health Table
        const allNodes = [];
        zones.forEach((z) => {
            (z.nodes || []).forEach((n) => {
                allNodes.push({ ...n, zone_std: z.std_rssi, zone_drop: z.baseline_drop || 0 });
            });
        });
        const onlineCount = allNodes.filter((n) => n.online).length;
        const onlineEl = document.getElementById("kpi-sensors-online");
        const totalEl = document.getElementById("kpi-sensors-total");
        if (onlineEl) onlineEl.textContent = onlineCount;
        if (totalEl) totalEl.textContent = allNodes.length;

        // KPI: Peak Signal Drop
        const peakDrop = zones.reduce((acc, z) => {
            const d = Math.abs(z.baseline_drop || 0);
            return d > acc ? d : acc;
        }, 0);
        const dropEl = document.getElementById("kpi-signal-drop");
        if (dropEl) {
            dropEl.innerHTML = `${peakDrop.toFixed(1)} <span class="kpi-unit">dBm</span>`;
        }

        // KPI: Anomalies
        const anomalies = state.active_anomalies || [];
        const anomEl = document.getElementById("kpi-anomaly-count");
        if (anomEl) {
            anomEl.textContent = anomalies.length;
            anomEl.style.color = anomalies.length > 0 ? "var(--danger)" : "var(--accent-green)";
        }

        // Heatmap
        updateHeatmap(state.heatmap, zones);

        // Time-series chart
        const activeZones = zones.filter((z) => (z.nodes || []).length > 0 || z.mean_rssi !== 0);
        const avgRssi = activeZones.length
            ? activeZones.reduce((s, z) => s + z.mean_rssi, 0) / activeZones.length
            : -45;
        if (tsChart) {
            timeLabels.push(formatTime(state.timestamp));
            rssiSeries.push(Number(avgRssi.toFixed(2)));
            occupancySeries.push(totalOcc);
            if (timeLabels.length > MAX_SERIES_POINTS) {
                timeLabels.shift();
                rssiSeries.shift();
                occupancySeries.shift();
            }
            tsChart.update("none");
        }

        // Sensor Health Table
        const tbody = document.getElementById("sensor-tbody");
        if (tbody) {
            if (allNodes.length === 0) {
                tbody.innerHTML = '<tr><td colspan="8" class="empty-row">Waiting for sensor data…</td></tr>';
            } else {
                tbody.innerHTML = allNodes
                    .map((n) => {
                        const simBadge = n.simulated ? ' <span class="badge badge-amber badge-sm">SIM</span>' : "";
                        const statusBadge = n.online
                            ? '<span class="badge badge-green">ONLINE</span>'
                            : '<span class="badge badge-danger">OFFLINE</span>';
                        return `<tr>
                            <td>${n.zone_id}</td>
                            <td>${n.node_id}${simBadge}</td>
                            <td>${Number(n.last_rssi).toFixed(1)} dBm</td>
                            <td>${Number(n.zone_std || 0).toFixed(2)}</td>
                            <td>${Number(n.zone_drop || 0).toFixed(2)} dBm</td>
                            <td>${Number(n.sampling_rate_hz || 0).toFixed(2)} Hz</td>
                            <td>${statusBadge}</td>
                            <td>${formatTime(n.last_seen)}</td>
                        </tr>`;
                    })
                    .join("");
            }
        }

        // Smart Building Energy Cards
        const energyWrap = document.getElementById("energy-cards");
        if (energyWrap) {
            zones.forEach((z) => {
                const card = energyWrap.querySelector(`[data-zone="${z.zone_id}"]`);
                if (!card) return;
                const statusDiv = card.querySelector(".energy-status");
                const savingsDiv = card.querySelector(".energy-savings");
                if (z.presence) {
                    card.classList.remove("eco");
                    card.classList.add("active");
                    if (statusDiv) statusDiv.textContent = "Active Comfort";
                    if (savingsDiv) savingsDiv.textContent = `${z.estimated_count} occupant(s)`;
                } else {
                    card.classList.remove("active");
                    card.classList.add("eco");
                    if (statusDiv) statusDiv.textContent = "Eco Standby";
                    if (savingsDiv) savingsDiv.textContent = "~180 W saved";
                }
            });
        }

        // Cross-Zone Movement Log
        const moveLog = document.getElementById("movement-log");
        if (moveLog) {
            const moves = state.movements || [];
            if (moves.length === 0) {
                moveLog.innerHTML = '<li class="empty-row">No movement events yet</li>';
            } else {
                moveLog.innerHTML = moves
                    .slice(-10)
                    .reverse()
                    .map((m) => `<li>${m.from} → ${m.to} (${formatTime(m.timestamp)})</li>`)
                    .join("");
            }
        }

        // Dwell Times
        const dwellList = document.getElementById("dwell-list");
        if (dwellList && state.dwell_times) {
            const vals = Object.values(state.dwell_times);
            const maxDwell = Math.max(10, ...vals);
            dwellList.innerHTML = ["ZONE_A", "ZONE_B", "ZONE_C", "ZONE_D"]
                .map((zid) => {
                    const secs = Number(state.dwell_times[zid] || 0);
                    const pct = Math.min(100, Math.round((secs / maxDwell) * 100));
                    return `<div class="dwell-item">
                        <span class="dwell-zone">${zid}</span>
                        <div class="dwell-bar-wrap"><div class="dwell-bar" style="width:${pct}%"></div></div>
                        <span class="dwell-val">${secs.toFixed(0)}s</span>
                    </div>`;
                })
                .join("");
        }

        // Forecast Panel
        const forecast = state.forecast || {};
        const trendEl = document.getElementById("forecast-trend");
        const nextEl = document.getElementById("forecast-next");
        if (trendEl) {
            const t = forecast.trend || "stable";
            trendEl.textContent =
                t === "increasing" ? "↑ Increasing" : t === "decreasing" ? "↓ Decreasing" : "→ Stable";
        }
        if (nextEl) {
            nextEl.textContent = Number(forecast.next_estimate || 0).toFixed(1);
        }
    }

    // ── WebSocket Connection with Reconnect ──────────────────────────
    function connectWebSocket() {
        const proto = window.location.protocol === "https:" ? "wss" : "ws";
        const url = `${proto}://${window.location.host}/ws/dashboard`;
        ws = new WebSocket(url);

        ws.onopen = () => {
            reconnectDelay = 1000;
        };

        ws.onmessage = (event) => {
            try {
                const data = JSON.parse(event.data);
                renderDashboardState(data);
            } catch (e) {
                console.error("WS parse error:", e);
            }
        };

        ws.onclose = () => {
            setTimeout(connectWebSocket, reconnectDelay);
            reconnectDelay = Math.min(reconnectDelay * 2, 15000);
        };
    }

    // ── Admin & UI Event Handlers ────────────────────────────────────
    function bindActions() {
        const logoutBtn = document.getElementById("btn-logout");
        if (logoutBtn) {
            logoutBtn.addEventListener("click", async () => {
                try {
                    await fetch("/api/auth/logout", { method: "POST" });
                } catch (_) {}
                localStorage.removeItem("access_token");
                document.cookie = "access_token=; Path=/; Max-Age=0";
                window.location.href = "/login";
            });
        }

        const modalCal = document.getElementById("modal-calibrate");
        const btnCal = document.getElementById("btn-calibrate");
        const btnCalConfirm = document.getElementById("modal-calibrate-confirm");
        const btnCalCancel = document.getElementById("modal-calibrate-cancel");

        if (btnCal && modalCal) {
            btnCal.addEventListener("click", () => (modalCal.style.display = "flex"));
        }
        if (btnCalCancel && modalCal) {
            btnCalCancel.addEventListener("click", () => (modalCal.style.display = "none"));
        }
        if (btnCalConfirm && modalCal) {
            btnCalConfirm.addEventListener("click", async () => {
                await fetch("/api/admin/calibrate", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
                    body: JSON.stringify({}),
                });
                modalCal.style.display = "none";
            });
        }

        const secToggle = document.getElementById("toggle-security");
        if (secToggle) {
            secToggle.addEventListener("change", async () => {
                await fetch("/api/admin/security-mode", {
                    method: "POST",
                    headers: getAuthHeaders(),
                });
            });
        }

        const btnSimStart = document.getElementById("btn-sim-start");
        if (btnSimStart) {
            btnSimStart.addEventListener("click", async () => {
                await fetch("/api/simulator/start", { method: "POST", headers: getAuthHeaders() });
            });
        }

        const btnSimStop = document.getElementById("btn-sim-stop");
        if (btnSimStop) {
            btnSimStop.addEventListener("click", async () => {
                await fetch("/api/simulator/stop", { method: "POST", headers: getAuthHeaders() });
            });
        }

        const btnExport = document.getElementById("btn-export");
        if (btnExport) {
            btnExport.addEventListener("click", () => {
                window.location.href = "/api/admin/export";
            });
        }

        const btnClear = document.getElementById("btn-clear");
        if (btnClear) {
            btnClear.addEventListener("click", async () => {
                await fetch("/api/admin/clear", { method: "POST", headers: getAuthHeaders() });
            });
        }

        // Add Node / Connect Smartphone Modal
        const modalAddNode = document.getElementById("modal-add-node");
        const btnAddNode = document.getElementById("btn-add-node");
        const btnAddNodeClose = document.getElementById("modal-add-node-close");
        const btnAddNodeSave = document.getElementById("modal-add-node-save");
        const phoneBox = document.getElementById("phone-connect-box");
        const phoneUrlEl = document.getElementById("phone-connect-url");

        if (btnAddNode && modalAddNode) {
            btnAddNode.addEventListener("click", async () => {
                modalAddNode.style.display = "flex";
                try {
                    const r = await fetch("/api/nodes", { headers: getAuthHeaders() });
                    if (r.ok) {
                        const info = await r.json();
                        const z = document.getElementById("new-node-zone").value.trim() || "ZONE_B";
                        const n = document.getElementById("new-node-id").value.trim() || "PHONE_01";
                        phoneUrlEl.textContent = `${info.edge_base_url}?zone=${encodeURIComponent(z)}&node=${encodeURIComponent(n)}`;
                        phoneBox.style.display = "block";
                    }
                } catch (_) {}
            });
        }
        if (btnAddNodeClose && modalAddNode) {
            btnAddNodeClose.addEventListener("click", () => {
                modalAddNode.style.display = "none";
            });
        }
        if (btnAddNodeSave && modalAddNode) {
            btnAddNodeSave.addEventListener("click", async () => {
                const zone_id = document.getElementById("new-node-zone").value.trim();
                const node_id = document.getElementById("new-node-id").value.trim();
                const x = parseFloat(document.getElementById("new-node-x").value || "5");
                const y = parseFloat(document.getElementById("new-node-y").value || "5");
                const resp = await fetch("/api/nodes", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
                    body: JSON.stringify({ zone_id, node_id, x, y }),
                });
                if (resp.ok) {
                    const data = await resp.json();
                    phoneUrlEl.textContent = data.edge_url;
                    phoneBox.style.display = "block";
                }
            });
        }

        // RF Sensitivity Tuner
        const btnSaveThresh = document.getElementById("btn-save-thresholds");
        if (btnSaveThresh) {
            fetch("/api/admin/thresholds")
                .then((r) => (r.ok ? r.json() : null))
                .then((t) => {
                    if (!t) return;
                    const dropEl = document.getElementById("tuner-drop");
                    const stdEl = document.getElementById("tuner-std");
                    if (dropEl) dropEl.value = t.attenuation_drop_threshold;
                    if (stdEl) stdEl.value = t.rolling_std_threshold;
                })
                .catch(() => {});

            btnSaveThresh.addEventListener("click", async () => {
                const attenuation_drop_threshold = parseFloat(document.getElementById("tuner-drop").value);
                const rolling_std_threshold = parseFloat(document.getElementById("tuner-std").value);
                const resp = await fetch("/api/admin/thresholds", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
                    body: JSON.stringify({ attenuation_drop_threshold, rolling_std_threshold }),
                });
                if (resp.ok && window.sgShowToast) {
                    window.sgShowToast("RF sensitivity thresholds updated.");
                }
            });
        }

        // Automated Email Reports Controls
        const emailSel = document.getElementById("email-receiver-select");
        const emailAddInput = document.getElementById("email-add-input");
        const emailAddBtn = document.getElementById("btn-email-add");
        const emailInterval = document.getElementById("email-interval");
        const emailEnabled = document.getElementById("toggle-email-enabled");
        const emailAppPw = document.getElementById("email-app-pw");
        const emailSaveBtn = document.getElementById("btn-email-save");
        const emailTestBtn = document.getElementById("btn-email-test");
        const emailStatusText = document.getElementById("email-status-text");

        function renderEmailConfig(cfg) {
            if (!cfg) return;
            if (emailSel) {
                const list = cfg.saved_receivers || ["ramanghadi04@gmail.com"];
                emailSel.innerHTML = list
                    .map((m) => `<option value="${m}" ${m === cfg.receiver_email ? "selected" : ""}>${m}</option>`)
                    .join("");
            }
            if (emailInterval) emailInterval.value = cfg.interval_minutes;
            if (emailEnabled) emailEnabled.checked = !!cfg.enabled;
            if (emailStatusText) {
                emailStatusText.textContent = `Status: ${cfg.last_status || "Ready"} | Interval: every ${cfg.interval_minutes} min | Receiver: ${cfg.receiver_email}`;
            }
        }

        if (emailSel) {
            fetch("/api/admin/email-settings", { headers: getAuthHeaders() })
                .then((r) => (r.ok ? r.json() : null))
                .then(renderEmailConfig)
                .catch(() => {});

            const saveEmail = async (extraPayload = {}) => {
                const payload = {
                    enabled: emailEnabled ? emailEnabled.checked : true,
                    receiver_email: emailSel.value,
                    interval_minutes: parseFloat(emailInterval?.value || "2"),
                    ...extraPayload,
                };
                if (emailAppPw && emailAppPw.value.trim()) {
                    payload.smtp_app_password = emailAppPw.value.trim();
                }
                const res = await fetch("/api/admin/email-settings", {
                    method: "POST",
                    headers: { "Content-Type": "application/json", ...getAuthHeaders() },
                    body: JSON.stringify(payload),
                });
                if (res.ok) {
                    const cfg = await res.json();
                    renderEmailConfig(cfg);
                    if (emailAppPw) emailAppPw.value = "";
                    if (window.sgShowToast) window.sgShowToast("Email report settings saved.");
                }
            };

            emailSel.addEventListener("change", () => saveEmail());
            emailSaveBtn?.addEventListener("click", () => saveEmail());
            emailAddBtn?.addEventListener("click", async () => {
                const newMail = emailAddInput?.value.trim();
                if (!newMail) return;
                await saveEmail({ add_receiver: newMail });
                emailAddInput.value = "";
            });
            emailTestBtn?.addEventListener("click", async () => {
                const res = await fetch("/api/admin/email-test", {
                    method: "POST",
                    headers: getAuthHeaders(),
                });
                if (res.ok) {
                    const data = await res.json();
                    if (emailStatusText) emailStatusText.textContent = `Status: ${data.status}`;
                    if (window.sgShowToast) window.sgShowToast(data.sent ? "Email sent!" : "Report logged (set App Password for live Gmail).");
                }
            });
        }
    }

    // ── Boot ─────────────────────────────────────────────────────────
    document.addEventListener("DOMContentLoaded", () => {
        initTimeSeriesChart();
        updateHeatmap(null, []);
        bindActions();
        connectWebSocket();

        // Fetch initial state immediately
        fetch("/api/status", { headers: getAuthHeaders() })
            .then((r) => (r.ok ? r.json() : null))
            .then((data) => {
                if (data) renderDashboardState(data);
            })
            .catch(() => {});
    });
})();
