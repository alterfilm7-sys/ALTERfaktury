"""Instaluje biblioteki i tworzy skrót ALTERfaktury na pulpicie. Uruchamiane przez INSTALUJ.bat."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def main():
    print("1/3  Instaluję potrzebne biblioteki…")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "--upgrade", "-r",
                        os.path.join(HERE, "requirements.txt")])
    if r.returncode != 0:
        print("\nNie udało się zainstalować bibliotek. Sprawdź internet i uruchom INSTALUJ.bat jeszcze raz.")
        return 1

    print("\n2/3  Tworzę ikonę na pulpicie…")
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    app = os.path.join(HERE, "app.py")
    ico = os.path.join(HERE, "ikona.ico")
    ps = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'ALTERfaktury.lnk'));"
        f"$s.TargetPath={ps_quote(pyw)};"
        f"$s.Arguments={ps_quote(chr(34) + app + chr(34))};"
        f"$s.WorkingDirectory={ps_quote(HERE)};"
        f"$s.IconLocation={ps_quote(ico)};"
        "$s.Description='Archiwum faktur z KSeF';"
        "$s.Save()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps])
    if r.returncode != 0:
        print("Nie udało się utworzyć skrótu. Program uruchomisz plikiem app.py w tym folderze.")
        return 1
    print("\n3/3  Ustawiam codzienne sprawdzanie przypomnień (10:00)…")
    task = (
        "$a=New-ScheduledTaskAction -Execute " + ps_quote(pyw) + " -Argument " + ps_quote(chr(34) + app + chr(34) + " --przypomnienia")
        + " -WorkingDirectory " + ps_quote(HERE) + ";"
        "$t=New-ScheduledTaskTrigger -Daily -At 10:00;"
        "$s=New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries;"
        "Register-ScheduledTask -TaskName 'ALTERfaktury przypomnienia' -Action $a -Trigger $t -Settings $s "
        "-Description 'Przypomnienia o rocznych płatnościach' -Force | Out-Null"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", task])
    if r.returncode != 0:
        print("Nie udało się ustawić przypomnień w tle. Pokażą się przy uruchomieniu programu.")
    print("\nGotowe. Na pulpicie jest ikona ALTERfaktury.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
