# Construction de LumiCalendar.app (PyInstaller, sur un Mac). Voir mac/construire.sh.
import os
import sys

sys.path.insert(0, os.path.abspath(".."))
from lumicalendar import VERSION  # noqa: E402

a = Analysis(
    ["lumicalendar_mac.py"],
    pathex=[os.path.abspath("..")],
    datas=[("../lumicalendar/static", "lumicalendar/static")],
    hiddenimports=["lumicalendar.moteur", "lumicalendar.web", "lumicalendar.planning", "lumicalendar.osc",
                   "lumicalendar.textes", "lumicalendar.commun"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="LumiCalendar", console=False,
          target_arch=os.environ.get("ARCH_CIBLE", "universal2"))
coll = COLLECT(exe, a.binaries, a.datas, name="LumiCalendar")
app = BUNDLE(
    coll,
    name="LumiCalendar.app",
    icon="LumiCalendar.icns",
    bundle_identifier="com.luminariste.lumicalendar",
    version=VERSION,
    info_plist={
        "CFBundleName": "LumiCalendar",
        "CFBundleDisplayName": "LumiCalendar",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.utilities",
        "NSLocalNetworkUsageDescription": "LumiCalendar pilote le MiniMad et surveille les appareils du réseau de l'installation.",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True, "NSAllowsArbitraryLoads": True},
    },
)
