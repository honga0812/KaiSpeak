#!/usr/bin/env python3
"""
KaiSpeak B -> A App Store Release Packager
Converts verified Beta build (B.YY.MM.DD.NN) into Apple App Store Production build (A.YY.MM.DD.NN),
stripping/locking all test buttons, simulator shortcuts, Admin Center backdoors, and manual API key inputs.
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
    [onclick*="simulateQuestEval"],
    [onclick*="simulateMissedDays"],
    [onclick*="simulateEnergy"],
    [onclick*="addTestEnergy"],
    #adminCenterModal,
    #btnToggleLogAdminMode,
    #geminiApiKeyInput {
      display: none !important;
      visibility: hidden !important;
      pointer-events: none !important;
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
            '[onclick*="simulateQuestEval"]',
            '[onclick*="simulateMissedDays"]',
            '#adminCenterModal',
            '#btnToggleLogAdminMode'
          ];
          selectors.forEach(function (sel) {
            document.querySelectorAll(sel).forEach(function (el) { el.remove(); });
          });
          document.querySelectorAll('button').forEach(function (btn) {
            var txt = (btn.textContent || '').trim();
            if (txt.indexOf('模擬獲得 50 能量') !== -1 || txt.indexOf('管理員登入後台') !== -1 || txt.indexOf('模擬通關') !== -1) {
              btn.remove();
            }
          });
          document.querySelectorAll('div, span').forEach(function (el) {
            if (el.children.length === 0 && (el.textContent || '').trim() === '模擬測試：' && el.parentElement) {
              el.parentElement.remove();
            }
          });
        } catch (e) {}
        window.openAdminCenterModal = noop;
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

    # 1. Flip channel flag and version B -> A
    out = html.replace('const KAI_BUILD_CHANNEL = "BETA";', 'const KAI_BUILD_CHANNEL = "APPSTORE_PROD";')
    out = out.replace(beta_ver, prod_ver)

    # 2. Inject App Store Lockdown CSS & JS
    assert "</head>" in out and "</body>" in out
    out = out.replace("</head>", LOCKDOWN_CSS + "\n</head>", 1)
    out = out.replace("</body>", LOCKDOWN_JS + "\n</body>", 1)

    # 3. Pre-flight compliance checks
    assert 'const KAI_BUILD_CHANNEL = "APPSTORE_PROD";' in out, "Channel flag not flipped"
    assert prod_ver in out and beta_ver not in out, "Version replacement incomplete"
    assert not re.search(r"AIzaSy[0-9A-Za-z_-]{20,}", out), "SECURITY FAIL: Hardcoded Google API key detected!"
    assert "kai-appstore-lockdown-js" in out, "Lockdown script missing"

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT.write_text(out, encoding="utf-8")
    print(f"[OK] KaiSpeak App Store Release built: {beta_ver} -> {prod_ver}")
    print(f"     Output: {OUT} ({OUT.stat().st_size:,} bytes)")
    print("     Locked: .dev-simulate-btn, simulateQuestEval, simulateMissedDays, 50-energy sim, Admin Center, LogAdminMode")
    print("     AI Gateway: https://kaispeak-ai-gateway.honga-ggai.workers.dev/ (0 hardcoded AIza keys)")


if __name__ == "__main__":
    main()
