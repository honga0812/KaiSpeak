#!/usr/bin/env python3
"""
KaiSpeak B -> A App Store Release Packager
Converts verified Beta build (B.YY.MM.DD.NN) into Apple App Store Production build (A.YY.MM.DD.NN),
stripping/locking ALL test buttons, simulator shortcuts, Admin Center, Security Gateway,
API key / QR sync modals, and live diagnostics tools.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "index.html"
OUT_DIR = ROOT / "release_appstore"
OUT = OUT_DIR / "index.html"

LOCKDOWN_CSS = """
  <!-- KAI_APPSTORE_PROD_LOCKDOWN_CSS -->
  <style id="kai-appstore-lockdown-css">
    .dev-simulate-btn,
    [onclick*="openAdminCenterModal"],
    [onclick*="openGeminiApiKeyModal"],
    [onclick*="openQrSyncKeyModal"],
    [onclick*="runAiLiveDiagnostics"],
    [onclick*="addSimulatedEnergy"],
    [onclick*="cycleTestStreak"],
    [onclick*="previewCelebrationCeremony"],
    [onclick*="simulateQuestEval"],
    [onclick*="simulateMissedDays"],
    [onclick*="simulateEnergy"],
    [onclick*="addTestEnergy"],
    #btnLiveDiagnostics,
    #adminCenterModal,
    #geminiApiKeyModal,
    #qrSyncKeyModal,
    #btnToggleLogAdminMode,
    #geminiApiKeyInput {
      display: none !important;
      visibility: hidden !important;
      pointer-events: none !important;
    }
    #aiConnectionStatusBadge {
      pointer-events: none !important;
      cursor: default !important;
    }
  </style>
"""

LOCKDOWN_JS = """
  <!-- KAI_APPSTORE_PROD_LOCKDOWN_JS -->
  <script id="kai-appstore-lockdown-js">
    (function () {
      if (typeof window === 'undefined') return;
      window.KAI_BUILD_CHANNEL = 'APPSTORE_PROD';
      var noop = function () { return false; };
      function lockAllDevHooks() {
        try {
          var selectors = [
            '.dev-simulate-btn',
            '[onclick*="openAdminCenterModal"]',
            '[onclick*="openGeminiApiKeyModal"]',
            '[onclick*="openQrSyncKeyModal"]',
            '[onclick*="runAiLiveDiagnostics"]',
            '[onclick*="addSimulatedEnergy"]',
            '[onclick*="cycleTestStreak"]',
            '[onclick*="previewCelebrationCeremony"]',
            '[onclick*="simulateQuestEval"]',
            '[onclick*="simulateMissedDays"]',
            '#btnLiveDiagnostics',
            '#adminCenterModal',
            '#geminiApiKeyModal',
            '#qrSyncKeyModal',
            '#btnToggleLogAdminMode'
          ];
          selectors.forEach(function (sel) {
            document.querySelectorAll(sel).forEach(function (el) {
              var parent = el.parentElement;
              if (el.matches('[onclick*="simulateQuestEval"], [onclick*="previewCelebrationCeremony"]')) {
                var details = el.closest('details');
                if (details) details.remove();
              }
              if (el.matches('[onclick*="addSimulatedEnergy"], [onclick*="cycleTestStreak"], [onclick*="simulateMissedDays"]') && parent) {
                parent.remove();
              }
              el.remove();
            });
          });
          var badge = document.getElementById('aiConnectionStatusBadge');
          if (badge) {
            badge.removeAttribute('onclick');
            badge.style.pointerEvents = 'none';
            badge.style.cursor = 'default';
          }
          document.querySelectorAll('button, summary').forEach(function (btn) {
            var txt = (btn.textContent || '').trim();
            if (
              txt.indexOf('模擬獲得 50 能量') !== -1 ||
              txt.indexOf('測試天數') !== -1 ||
              txt.indexOf('系統後台') !== -1 ||
              txt.indexOf('安全閘道') !== -1 ||
              txt.indexOf('管理員登入後台') !== -1 ||
              txt.indexOf('模擬通關') !== -1 ||
              txt.indexOf('診斷連線') !== -1 ||
              txt.indexOf('掃碼同步金鑰') !== -1 ||
              txt.indexOf('評分音效免開麥測試') !== -1
            ) {
              var d = btn.closest('details');
              if (d) d.remove();
              else btn.remove();
            }
          });
          document.querySelectorAll('div, span').forEach(function (el) {
            if (el.children.length === 0 && (el.textContent || '').trim() === '模擬測試：' && el.parentElement) {
              el.parentElement.remove();
            }
          });
        } catch (e) {}
        window.openAdminCenterModal = noop;
        window.openGeminiApiKeyModal = noop;
        window.handleAiStatusBadgeClick = noop;
        window.openQrSyncKeyModal = noop;
        window.runAiLiveDiagnostics = noop;
        window.addSimulatedEnergy = noop;
        window.cycleTestStreak = noop;
        window.previewCelebrationCeremony = noop;
        window.simulateQuestEval = noop;
        window.simulateMissedDays = noop;
        window.toggleLogAdminMode = noop;
        if (window.SkyscraperGameEngine) {
          window.SkyscraperGameEngine.simulatePassCurrentFloor = noop;
          window.SkyscraperGameEngine.simulatePassAllFloors = noop;
        }
        if (window.BeastGameEngine) {
          window.BeastGameEngine.simulateAdvanceStage = noop;
          window.BeastGameEngine.simulateFinalAwakening = noop;
        }
        if (window.CandyMazeGameEngine) {
          window.CandyMazeGameEngine.simulatePassCurrentZone = noop;
        }
        if (window.AtlantisBossGameEngine) {
          window.AtlantisBossGameEngine.simulatePassInterview = noop;
          window.AtlantisBossGameEngine.simulatePassBoss = noop;
        }
        if (window.MeteorGameEngine) {
          window.MeteorGameEngine.simulatePassCurrentStage = noop;
        }
      }
      if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', lockAllDevHooks);
      } else {
        lockAllDevHooks();
      }
      window.addEventListener('load', lockAllDevHooks);
    })();
  </script>
"""


def main():
    html = SRC.read_text(encoding="utf-8")

    m = re.search(r'const\s+APP_VERSION\s*=\s*"(B\.\d{2}\.\d{2}\.\d{2}\.\d{2})"', html)
    if not m:
        sys.exit("ERROR: Could not find Beta APP_VERSION (B.YY.MM.DD.NN) in index.html")
    beta_ver = m.group(1)
    prod_ver = "A" + beta_ver[1:]

    # 1. Flip channel flag, dev simulator/video-unlock flags, and version B -> A
    out = html.replace('const KAI_BUILD_CHANNEL = "BETA";', 'const KAI_BUILD_CHANNEL = "APPSTORE_PROD";')
    out = out.replace('const DEV_SIMULATE_STAGE_CLEAR_ENABLED = true;', 'const DEV_SIMULATE_STAGE_CLEAR_ENABLED = false;')
    out = out.replace('const DEV_PREVIEW_UNLOCK_ALL_VIDEOS = true;', 'const DEV_PREVIEW_UNLOCK_ALL_VIDEOS = false;')
    out = out.replace(beta_ver, prod_ver)

    # 2. Strip external Cloudflare dashboard link inside hidden modal markup for App Store static scan safety
    out = out.replace('href="https://dash.cloudflare.com/"', 'href="#locked-gateway"')

    # 3. Inject App Store Lockdown CSS & JS
    assert "</head>" in out and "</body>" in out
    out = out.replace("</head>", LOCKDOWN_CSS + "\n</head>", 1)
    out = out.replace("</body>", LOCKDOWN_JS + "\n</body>", 1)

    # 4. Pre-flight compliance checks
    assert 'const KAI_BUILD_CHANNEL = "APPSTORE_PROD";' in out, "Channel flag not flipped"
    assert 'const DEV_SIMULATE_STAGE_CLEAR_ENABLED = false;' in out, "DEV_SIMULATE_STAGE_CLEAR_ENABLED not disabled"
    assert 'const DEV_PREVIEW_UNLOCK_ALL_VIDEOS = false;' in out, "DEV_PREVIEW_UNLOCK_ALL_VIDEOS not disabled"
    assert prod_ver in out and beta_ver not in out, "Version replacement incomplete"
    assert not re.search(r"AIzaSy[0-9A-Za-z_-]{20,}", out), "SECURITY FAIL: Hardcoded Google API key detected!"
    assert "dash.cloudflare.com" not in out, "External Cloudflare dashboard link still present!"
    for token in [
        "kai-appstore-lockdown-js",
        "addSimulatedEnergy",
        "cycleTestStreak",
        "geminiApiKeyModal",
        "qrSyncKeyModal",
        "btnLiveDiagnostics",
        "previewCelebrationCeremony",
        "adminCenterModal",
    ]:
        assert token in out, f"Lockdown verification missing token: {token}"

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out, encoding="utf-8")
    print(f"[OK] KaiSpeak App Store Release built: {beta_ver} -> {prod_ver}")
    print(f"     Output: {OUT} ({OUT.stat().st_size:,} bytes)")
    print("     Locked: ALL test/sim buttons (50-energy, cycleTestStreak, sound-test, missed-days, 5 island sims)")
    print("     Locked: Admin Center, Security Gateway, API Key / QR Sync modals, Live Diagnostics, LogAdminMode")
    print("     AI Gateway: https://kaispeak-ai-gateway.honga-ggai.workers.dev/ (0 hardcoded AIza keys, 0 dash links)")


if __name__ == "__main__":
    main()
