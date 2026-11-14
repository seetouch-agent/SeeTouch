import subprocess, time, xml.etree.ElementTree as ET
def adb(*a): return subprocess.run(["adb",*a],capture_output=True,text=True).stdout
def texts():
    adb("shell","uiautomator","dump","/sdcard/p.xml")
    raw=subprocess.run(["adb","exec-out","cat","/sdcard/p.xml"],capture_output=True,text=True).stdout
    try: root=ET.fromstring(raw)
    except Exception: return []
    return [n.get("text") for n in root.iter("node") if n.get("text")]
def log(m): print("[probe]",m,flush=True)
time.sleep(2)
for attempt in ("tap","touchscreen","motion","swipe","key"):
    before=texts()
    if attempt=="tap": adb("shell","input","tap","160","556")
    elif attempt=="touchscreen": adb("shell","input","touchscreen","tap","160","556")
    elif attempt=="motion":
        adb("shell","input","motionevent","DOWN","160","556")
        adb("shell","input","motionevent","UP","160","556")
    elif attempt=="swipe": adb("shell","input","swipe","160","556","160","557","80")
    else:
        adb("shell","input","keyevent","61"); time.sleep(1); adb("shell","input","keyevent","66")
    time.sleep(3)
    after=texts()
    log(f"{attempt}: changed={before!=after} after={after[:4]}")
    if before!=after and attempt!="key":
        break
