# ALTERfaktury

Jeden przycisk raz w miesiącu: program zbiera faktury z KSeF, z Gmaila (np. Claude) i ze skanów z telefonu, układa je w archiwum i przygotowuje maila do księgowej z fakturami spoza KSeF.

```
Faktury 2026\
└─ 11 - Listopad\
   ├─ Zakupowe\
   │  ├─ Orange Polska.pdf          ← KSeF
   │  ├─ x-kom.pdf                  ← KSeF
   │  ├─ Claude.pdf                 ← Gmail (spoza KSeF)
   │  ├─ Fotojoker.pdf              ← skan (spoza KSeF)
   │  └─ XML\ (oryginały z KSeF)
   ├─ Wystawione\
   │  ├─ Nazwa Klienta - FV-3-11-2026.pdf
   │  └─ XML\
   └─ Zestawienie 2026-11.csv
```

- **Zakupowe** nazywają się nazwą firmy. Dwie faktury tej samej firmy w miesiącu: `Orange Polska.pdf` i `Orange Polska (2).pdf`.
- **Wystawione** nazywają się `Klient - numer faktury`.
- Korekty mają na końcu ` - korekta`.
- Faktury pobrane wcześniej są pomijane. Pliki z pierwszej wersji programu same zmienią nazwy na nowe przy następnym zbieraniu.

## Aktualizacje

Program sam sprawdza przy uruchomieniu, czy jest nowa wersja. Jeśli jest, pokazuje okienko z listą zmian i przyciskiem **Zaktualizuj teraz**. Po kliknięciu pobiera nową wersję, podmienia pliki i uruchamia się ponownie. Ustawienia, hasła i archiwum zostają bez zmian, a poprzednia wersja zostaje w podfolderze `_poprzednia_wersja`.

## Gmail (faktura od Claude) i mail do księgowej – raz

1. Wejdź na **myaccount.google.com/apppasswords** (konto musi mieć włączoną weryfikację dwuetapową).
2. Utwórz hasło aplikacji o nazwie `ALTERfaktury` i skopiuj 16 liter.
3. W programie: **Ustawienia → Poczta i księgowa**: wpisz swój adres Gmail, wklej hasło aplikacji i wpisz adres księgowej. Kliknij **Sprawdź Gmail**.

Usługi z fakturami w mailu są w polu „Usługi”, jedna w linii: `Claude = from:anthropic`. Gdy dojdzie nowa, dopisz np. `Adobe = from:adobe`. Nazwa przed `=` staje się nazwą pliku.

## Faktury jednorazowe i roczne (np. Epidemic Sound)

Przy zbieraniu faktur program szuka w Gmailu maili z PDF-em i słowami *invoice / faktura / receipt / rachunek* od nadawców spoza listy usług. Dla każdego pokazuje okienko:

- **Dodaj do faktur** – zapisuje PDF w `Zakupowe` pod wpisaną nazwą i dołącza go do maila dla księgowej. Zaznacz **„Płacę to co roku”**, a program przypomni Ci tydzień przed kolejną płatnością.
- **To nie faktura** – program zapamięta ten mail i więcej o niego nie zapyta.
- **Zapytaj później** – zapyta przy następnym zbieraniu.

**Przypomnienia** wyskakują same: program sprawdza je codziennie o 10:00 (a jeśli komputer był wyłączony, to zaraz po włączeniu) i przy każdym uruchomieniu. W okienku wybierasz **Opłacę / zostaje**, **Rezygnuję** albo **Przypomnij jutro**. Subskrypcje opłacone wcześniej dodasz ręcznie w **Ustawienia → Przypomnienia** (nazwa i data ostatniej płatności).

## Skany z telefonu – raz

1. W **Dysku Google na komputerze** (aplikacja Google Drive na Windowsa) utwórz folder `Faktury-skany`.
2. W programie: **Ustawienia → Skany** wskaż ten folder (np. `G:\Mój dysk\Faktury-skany`).
3. Papierową fakturę skanujesz w telefonie: aplikacja **Dysk Google → + → Skanuj** i zapis do `Faktury-skany`.

Przy zbieraniu faktur program bierze skany z wybranego miesiąca, pokazuje okienko z podglądem i pyta o nazwę firmy, a potem przenosi plik do `Zakupowe`. Skany z innych miesięcy czekają w folderze.

## Co miesiąc (do 7. dnia)

1. Kliknij ikonę **ALTERfaktury** → **ZBIERZ FAKTURY ZA …**
2. W panelu **Dla księgowej** zobaczysz faktury spoza KSeF. Kliknij **Wyślij księgowej…**, sprawdź treść (możesz ją zmienić) i kliknij **Wyślij**. Mail wychodzi z Twojego Gmaila i ląduje w Wysłanych.
3. Faktury z KSeF księgowa pobiera sama, więc mail ich nie zawiera.

## Wystawianie faktur stałym klientom

Przycisk **Wystaw faktury** w górnym pasku. Program bierze ostatnią fakturę każdego klienta z archiwum (`Wystawione\XML`) i kopiuje z niej wszystko: dane klienta, opis usługi, zwolnienie z VAT, rachunek. Ty wpisujesz tylko kwotę przy klientach, którym w tym miesiącu wystawiasz fakturę.

- **Numer** program bierze z KSeF: najwyższy numer w roku + 1 (np. `13/2026`). W nowym roku zaczyna od `1/2027`.
- **Data wystawienia** to domyślnie dziś, **data wykonania usługi** też. Obie możesz zmienić na górze okna. **Termin płatności** to najwyżej 5 dni; jeśli wypada w weekend albo święto, cofa się na ostatni dzień roboczy.
- **Podgląd PDF** pokazuje faktury ze znakiem „PODGLĄD”, nic jeszcze nie wysyłając.
- **Wystaw w KSeF…** pokazuje tabelę do potwierdzenia. Dopiero przycisk **Wystaw** wysyła faktury. Program czeka na numer KSeF i zapisuje PDF, XML i UPO w `Wystawione`.
- **Faktury z KSeF nie da się usunąć.** Błąd poprawia się korektą w Aplikacji Podatnika.
- Nowego klienta, drugą fakturę w miesiącu i korektę wystawiasz jak dotąd w Aplikacji Podatnika. Po zebraniu faktur program sam nauczy się nowego klienta.
- Żeby klienci pojawili się na liście, archiwum musi zawierać ich wcześniejsze faktury. Jeśli kogoś brakuje, zbierz faktury za miesiąc, w którym ostatnio mu wystawiałeś.

### Token do wystawiania (raz)

Do wystawiania potrzebny jest **osobny token** z uprawnieniem **wystawiania faktur**. Token do archiwum zostaje tylko do odczytu.

1. **Najpierw test:** wygeneruj token w testowej Aplikacji Podatnika (ap-test.ksef.mf.gov.pl). W **Ustawienia → Wystawianie** zostaw „Test” i wklej token. Faktury testowe trafiają do folderu `Faktury TEST KSeF`, nie do archiwum, i nie mają skutków prawnych.
2. **Potem produkcja:** w prawdziwej Aplikacji Podatnika wygeneruj token z uprawnieniem wystawiania faktur. W **Ustawienia → Wystawianie** przełącz na „Produkcja” i wklej go. Okno wystawiania zmieni pasek z żółtego „TRYB TESTOWY” na zielony „PRODUKCJA”.

## Token KSeF (jeśli kiedyś trzeba będzie wygenerować nowy)

Aplikacja Podatnika KSeF → Tokeny → Generuj token → tylko przeglądanie faktur. Wklej w **Ustawienia → KSeF i archiwum**.

Hasła (token KSeF i hasło aplikacji Gmail) są w Menedżerze poświadczeń Windows, nie w plikach.

## Gdy coś nie działa

Skopiuj czerwony komunikat ✗ z okna programu do rozmowy z Claude.
