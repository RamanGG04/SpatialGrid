/**
 * SpatialGrid — Unified Dual-Navigation Component
 * Renders:
 *   1. Always-visible Top Navbar (Hamburger + Quick Links + Heartbeat + Auth Badge)
 *   2. Collapsible Left Slide-Out Drawer (Hidden by default; opens on Hamburger click)
 *   3. Global Armed Security Mode Intrusion Alert Banner + Optional Web Audio Chime
 */
(function () {
    "use strict";

    const path = window.location.pathname || "/landing";
    const isActive = (href) => (path === href ? "active" : "");

    const TOP_LINKS = [
        { href: "/landing", label: "Home" },
        { href: "/dashboard", label: "Command Center" },
        { href: "/building", label: "Smart Building" },
        { href: "/analytics", label: "Analytics" },
        { href: "/reports", label: "Audit Reports" },
        { href: "/system", label: "System" },
        { href: "/edge", label: "Mobile Edge" },
    ];

    const PLATFORM_LINKS = [
        { href: "/landing", label: "Overview" },
        { href: "/architecture", label: "Architecture" },
        { href: "/methodology", label: "RF Methodology" },
        { href: "/docs", label: "Setup & Cloud Deploy" },
    ];

    const OPS_LINKS = [
        { href: "/dashboard", label: "Command Center" },
        { href: "/building", label: "Smart Building" },
        { href: "/analytics", label: "Historical Analytics" },
        { href: "/reports", label: "Audit Reports" },
        { href: "/system", label: "System Diagnostics" },
        { href: "/edge", label: "Mobile Edge Sensor" },
    ];

    const ADMIN_LINKS = [
        { href: "/admin", label: "Admin Control Center" },
        { href: "/crowd-guard", label: "Crowd Guard" },
        { href: "/cleaning-trigger", label: "Cleaning Trigger" },
        { href: "/night-watch", label: "After-Hours Watch" },
        { href: "/safety-check", label: "Safety Check Timer" },
        { href: "/triangulation", label: "Multi-BSSID Triangulation" },
    ];

    function buildMarkup() {
        const topLinksHtml = TOP_LINKS.map(
            (l) => `<a href="${l.href}" class="sg-top-link ${isActive(l.href)}">${l.label}</a>`
        ).join("");

        const platHtml = PLATFORM_LINKS.map(
            (l) => `<a href="${l.href}" class="drawer-link ${isActive(l.href)}">${l.label}</a>`
        ).join("");

        const opsHtml = OPS_LINKS.map(
            (l) => `<a href="${l.href}" class="drawer-link ${isActive(l.href)}">${l.label}</a>`
        ).join("");

        return `
        <header class="sg-topbar">
            <div class="sg-top-left">
                <button class="sg-hamburger" id="sg-hamburger" aria-label="Open navigation drawer" title="Menu">&#9776;</button>
                <a href="/landing" class="brand">
                    <span class="brand-mark"></span>
                    <span>SpatialGrid</span>
                </a>
            </div>
            <nav class="sg-top-links">${topLinksHtml}</nav>
            <div class="sg-top-right">
                <span class="sg-pill" id="sg-heartbeat-pill">
                    <span class="sg-pill-dot"></span>
                    <span id="sg-heartbeat-text">SYNC</span>
                </span>
                <span class="sg-role-badge" id="sg-user-badge">GUEST</span>
                <button class="sg-auth-btn" id="sg-auth-action">Sign In</button>
            </div>
        </header>

        <div class="sg-global-alert" id="sg-global-alert">
            SECURITY INTRUSION ALERT — Armed Security Mode is ON and occupancy was detected!
            <a href="/building" style="text-decoration:underline;margin-left:0.5rem;">View Incidents</a>
        </div>

        <div class="drawer-backdrop" id="sg-drawer-backdrop"></div>
        <aside class="side-drawer" id="sg-side-drawer" aria-hidden="true">
            <div class="drawer-header">
                <a href="/landing" class="brand"><span class="brand-mark"></span><span>SpatialGrid</span></a>
                <button class="drawer-close" id="sg-drawer-close" aria-label="Close menu">&times;</button>
            </div>
            <div class="drawer-section">
                <div class="drawer-label">Platform</div>
                <nav class="drawer-nav">${platHtml}</nav>
            </div>
            <div class="drawer-section">
                <div class="drawer-label">Operations</div>
                <nav class="drawer-nav">${opsHtml}</nav>
            </div>
            <div class="drawer-section" id="sg-admin-drawer-section" style="display:none;">
                <div class="drawer-label">Admin Automations</div>
                <nav class="drawer-nav">${ADMIN_LINKS.map((l) => `<a href="${l.href}" class="drawer-link ${isActive(l.href)}">${l.label}</a>`).join("")}</nav>
            </div>
            <div class="drawer-footer">
                <div id="sg-drawer-user" style="margin-bottom:0.6rem;color:var(--text);">Not signed in</div>
                <button class="btn-primary" id="sg-drawer-auth-btn" style="width:100%;">Sign In</button>
            </div>
        </aside>
        <div class="sg-toast" id="sg-toast"></div>
        <button class="sg-chat-fab" id="sg-chat-fab" title="SpatialGrid AI Assistant">AI</button>
        <div class="sg-chat-box" id="sg-chat-box">
            <div class="sg-chat-head">
                <span id="sg-chat-title">SpatialGrid AI</span>
                <button id="sg-chat-close" style="background:none;border:none;color:var(--muted);font-size:1.1rem;cursor:pointer;">&times;</button>
            </div>
            <div class="sg-chat-msgs" id="sg-chat-msgs"></div>
            <form class="sg-chat-form" id="sg-chat-form">
                <input type="text" id="sg-chat-input" placeholder="Ask about SpatialGrid..." autocomplete="off">
                <button type="submit">Send</button>
            </form>
        </div>
        `;
    }

    function playChime() {
        try {
            const Ctx = window.AudioContext || window.webkitAudioContext;
            if (!Ctx) return;
            const ctx = new Ctx();
            const osc = ctx.createOscillator();
            const gain = ctx.createGain();
            osc.type = "sine";
            osc.frequency.setValueAtTime(880, ctx.currentTime);
            gain.gain.setValueAtTime(0.05, ctx.currentTime);
            gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.35);
            osc.connect(gain);
            gain.connect(ctx.destination);
            osc.start();
            osc.stop(ctx.currentTime + 0.35);
        } catch (_) {}
    }

    window.sgShowToast = function (msg) {
        const el = document.getElementById("sg-toast");
        if (!el) return;
        el.textContent = msg;
        el.style.display = "block";
        clearTimeout(window.__sgToastTimer);
        window.__sgToastTimer = setTimeout(() => {
            el.style.display = "none";
        }, 3000);
    };

    document.addEventListener("DOMContentLoaded", () => {
        const mount = document.getElementById("sg-navbar-mount");
        if (mount) {
            mount.innerHTML = buildMarkup();
        } else {
            document.body.insertAdjacentHTML("afterbegin", buildMarkup());
        }

        const drawer = document.getElementById("sg-side-drawer");
        const backdrop = document.getElementById("sg-drawer-backdrop");
        const openBtn = document.getElementById("sg-hamburger");
        const closeBtn = document.getElementById("sg-drawer-close");

        const openDrawer = () => {
            drawer.classList.add("open");
            backdrop.classList.add("open");
            drawer.setAttribute("aria-hidden", "false");
        };
        const closeDrawer = () => {
            drawer.classList.remove("open");
            backdrop.classList.remove("open");
            drawer.setAttribute("aria-hidden", "true");
        };

        openBtn?.addEventListener("click", openDrawer);
        closeBtn?.addEventListener("click", closeDrawer);
        backdrop?.addEventListener("click", closeDrawer);
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape") closeDrawer();
        });

        // Auth state check
        const token = localStorage.getItem("access_token");
        const headers = token ? { Authorization: `Bearer ${token}` } : {};
        const badgeEl = document.getElementById("sg-user-badge");
        const authBtn = document.getElementById("sg-auth-action");
        const drawerUserEl = document.getElementById("sg-drawer-user");
        const drawerAuthBtn = document.getElementById("sg-drawer-auth-btn");

        function setSignedOut() {
            if (badgeEl) badgeEl.textContent = "GUEST";
            const chatFab = document.getElementById("sg-chat-fab");
            const chatBox = document.getElementById("sg-chat-box");
            if (chatFab) chatFab.style.display = "none";
            if (chatBox) chatBox.classList.remove("open");
            if (authBtn) {
                authBtn.textContent = "Sign In";
                authBtn.onclick = () => (window.location.href = "/login");
            }
            if (drawerUserEl) drawerUserEl.textContent = "Not signed in";
            if (drawerAuthBtn) {
                drawerAuthBtn.textContent = "Sign In";
                drawerAuthBtn.onclick = () => (window.location.href = "/login");
            }
        }

        function initChatbotForRole(role) {
            const chatFab = document.getElementById("sg-chat-fab");
            const chatBox = document.getElementById("sg-chat-box");
            const chatClose = document.getElementById("sg-chat-close");
            const chatTitle = document.getElementById("sg-chat-title");
            const chatMsgs = document.getElementById("sg-chat-msgs");
            const chatForm = document.getElementById("sg-chat-form");
            const chatInput = document.getElementById("sg-chat-input");
            if (!chatFab || !chatBox) return;

            chatFab.style.display = "flex";
            chatTitle.textContent = role === "admin" ? "AI Assistant (ADMIN)" : "AI Assistant (VIEWER)";

            const addMsg = (text, isUser) => {
                const div = document.createElement("div");
                div.className = isUser ? "sg-msg-user" : "sg-msg-bot";
                div.textContent = text;
                chatMsgs.appendChild(div);
                chatMsgs.scrollTop = chatMsgs.scrollHeight;
            };

            if (!chatMsgs.dataset.greeted) {
                chatMsgs.dataset.greeted = "1";
                addMsg(
                    role === "admin"
                        ? "Hello Admin! Ask me about live occupancy, automations, calibration, or triangulation."
                        : "Hello! Ask me about live room occupancy, 2D heatmaps, PDF export, or analytics.",
                    false
                );
            }

            chatFab.onclick = () => chatBox.classList.toggle("open");
            chatClose.onclick = () => chatBox.classList.remove("open");

            chatForm.onsubmit = async (e) => {
                e.preventDefault();
                const msg = chatInput.value.trim();
                if (!msg) return;
                addMsg(msg, true);
                chatInput.value = "";
                try {
                    const tok = localStorage.getItem("access_token");
                    const res = await fetch("/api/ai/chat", {
                        method: "POST",
                        headers: {
                            "Content-Type": "application/json",
                            ...(tok ? { Authorization: `Bearer ${tok}` } : {}),
                        },
                        body: JSON.stringify({ message: msg }),
                    });
                    const data = await res.json();
                    addMsg(data.reply || "No response.", false);
                } catch (_) {
                    addMsg("Unable to reach AI assistant right now.", false);
                }
            };
        }

        function setSignedIn(username, role) {
            if (badgeEl) badgeEl.textContent = `${role.toUpperCase()} · ${username}`;
            initChatbotForRole(role);
            const adminSec = document.getElementById("sg-admin-drawer-section");
            const topNav = document.querySelector(".sg-top-links");
            if (role === "admin") {
                if (adminSec) adminSec.style.display = "block";
                if (topNav && !topNav.querySelector('a[href="/admin"]')) {
                    topNav.insertAdjacentHTML("beforeend", `<a href="/admin" class="sg-top-link ${isActive("/admin")}">Admin</a>`);
                }
            } else {
                if (adminSec) adminSec.style.display = "none";
            }
            const doLogout = async () => {
                try {
                    await fetch("/api/auth/logout", { method: "POST" });
                } catch (_) {}
                localStorage.removeItem("access_token");
                document.cookie = "access_token=; Path=/; Max-Age=0";
                window.location.href = "/login";
            };
            if (authBtn) {
                authBtn.textContent = "Logout";
                authBtn.onclick = doLogout;
            }
            if (drawerUserEl) drawerUserEl.textContent = `Signed in as ${username} (${role})`;
            if (drawerAuthBtn) {
                drawerAuthBtn.textContent = "Logout";
                drawerAuthBtn.onclick = doLogout;
            }
        }

        if (window.__SPATIAL_USER__ && window.__SPATIAL_USER__.username) {
            setSignedIn(window.__SPATIAL_USER__.username, window.__SPATIAL_USER__.role || "user");
        } else {
            fetch("/api/me", { headers })
                .then((r) => (r.ok ? r.json() : null))
                .then((u) => {
                    if (u && u.username) setSignedIn(u.username, u.role || "user");
                    else setSignedOut();
                })
                .catch(setSignedOut);
        }

        // Heartbeat & global armed intrusion alert
        let lastChimeAt = 0;
        async function pollHeartbeat() {
            const pill = document.getElementById("sg-heartbeat-pill");
            const pillText = document.getElementById("sg-heartbeat-text");
            const alertEl = document.getElementById("sg-global-alert");
            try {
                const res = await fetch("/api/status");
                if (!res.ok) throw new Error("status");
                const data = await res.json();
                pill?.classList.remove("offline");
                if (pillText) pillText.textContent = "LIVE";

                if (data.armed && (data.total_occupancy || 0) >= 1) {
                    if (alertEl) alertEl.style.display = "block";
                    if (Date.now() - lastChimeAt > 12000) {
                        lastChimeAt = Date.now();
                        playChime();
                    }
                } else if (alertEl) {
                    alertEl.style.display = "none";
                }
            } catch (_) {
                pill?.classList.add("offline");
                if (pillText) pillText.textContent = "OFFLINE";
            }
        }
        pollHeartbeat();
        setInterval(pollHeartbeat, 3000);
    });
})();
