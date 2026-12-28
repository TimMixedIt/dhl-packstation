# Road to 1.0

Ziel ist eine stabile HACS-Version, die vorhandene Stationen, Entitäten, Dashboard-Karten und Paketalarme beim Update weiterverwendet. Eine Neuinstallation soll über die Oberfläche möglich sein. Die Karten sollen zwischen aktuellen Fachzahlen, der DHL-Auslastung nach Wochentag und lokal aufgezeichneten Erfahrungswerten unterscheiden.

| Etappe | Stand | Freigabekriterium |
| --- | --- | --- |
| 1. Code und Zuverlässigkeit | Erledigt | Dashboard berechnet historische Werte bei Bedarf. Fehler beim Senden einer Benachrichtigung beeinträchtigen den Sensorstatus nicht. Die [GitHub-Prüfungen des Qualitätsstands](https://github.com/TimMixedIt/dhl-packstation/actions/runs/52036217183) sind grün. |
| 2. Installation, Upgrade und Rückkehr | Erledigt | Mit HA 2026.11.1 aus dem Paket installiert. 0.7.0 → 0.8.0b3 → Neustart → 0.7.0 erfolgreich. Vorhandene Geräte- und Entitäts-IDs, bisherige Historie und ein wartender Standardalarm blieben erhalten. |
| 3. DHL-Daten und Ausfälle | Teilweise geprüft | Packstation, Poststation und DeinFach haben in der Live-Stichprobe gültige Fachzahlen und DHL-Wochentagswerte geliefert. Fehlende Werte, Fehlerantworten, Fristen und Erholung sind automatisiert geprüft. Den Feldbetrieb über 48 Stunden im [Praxistestplan](TESTPLAN_DE.md) dokumentieren. |
| 4. HACS-Beta und iPhone | Beta veröffentlicht, iPhone offen | Die [Beta 0.8.0b3](https://github.com/TimMixedIt/dhl-packstation/releases/tag/0.8.0b3) ist verfügbar. Der HA-Marketplace hat den Katalogeintrag gefunden und Installation, Update und Rückkehr ausgeführt. Am iPhone den Alarm „Beim Losfahren“ mit einem realen Verlassen der Heimzone prüfen. Erwartet werden genau ein Push bei passenden Fächern und die richtige Station beim Öffnen der Navigation. |
| 5. Stable 0.8.0 | Stable-Release | [0.8.0](https://github.com/TimMixedIt/dhl-packstation/releases/tag/0.8.0) übernimmt die in der Beta getesteten Funktionen. Der laufende 48-Stunden-Test und der Push-Empfang auf einem echten iPhone bleiben Teil der Prüfung für 1.0. |
| 6. Version 1.0.0 | Stable-Release | 1.0.0 übernimmt die Funktionen der Betas 0.8.1b1 und 0.8.1b2. Der 48-Stunden-Test und der Alarm „Beim Losfahren“ auf einem echten iPhone sind noch nicht protokolliert. |

## Kompatibilität für 1.0

- Stationen bleiben über ihre gespeicherten DHL-Kennungen mit vorhandenen Geräten und Entitäten verbunden. Bestehende Dashboards und Automationen können die [dokumentierten Sensoren, Kartentypen und Alarmauslöser](../README.md) weiterverwenden.
- Optionale Kartenansichten und der Alarm beim Losfahren bleiben einzeln wählbar. Wenn DHL keine aktuellen Fächer meldet, sind die Fachzahlen nicht verfügbar. Die [Quellen und die Grenzen der Daten](SOURCES.md) sind dokumentiert.

## Für den Test auf dem iPhone

1. Im Marketplace **DHL Packstation** öffnen und bei **Erneut herunterladen** **0.8.0** auswählen. Home Assistant neu starten und das Dashboard auf dem iPhone neu laden. Vor dem Update ein Home-Assistant-Backup anlegen.
2. Zuhause einen Paketalarm mit **Beim Losfahren**, der eigenen Person, dem iPhone als Empfänger und einer Station mit passenden freien Fächern starten.
3. Die Heimzone mit dem iPhone verlassen. Zu Hause soll der Alarm warten. Beim Verlassen soll genau ein Push erscheinen. Den Navigationslink antippen und die Zielstation prüfen.

## Zurück zu 0.7.0

Vor dem Downgrade offene **Abfahrtsalarme** stoppen und ein vollständiges Home-Assistant-Backup aufbewahren. 0.7.0 kennt die Abfahrtsbedingung noch nicht. Die Version kann die seit 0.8 gesammelte Fachmengen-Historie beim nächsten Speichern aus dem Aktivitätsspeicher entfernen. Das Backup bewahrt sie für eine spätere Wiederherstellung.

Im Marketplace **Erneut herunterladen** wählen, Version **0.7.0** auswählen und Home Assistant neu starten. Wer neue Kartentypen der 0.8-Beta eingefügt hat, kann das ältere Dashboard aus dem Backup wiederherstellen oder die entsprechenden Karten vorübergehend entfernen. [HACS-Anleitung zur Versionsauswahl](https://www.hacs.xyz/docs/use/repositories/dashboard/#downloading-a-specific-version-of-a-repository)

## Testprotokoll

- In HA 2026.10.4 und 2026.11.1 löste ein simulierter Standortwechsel über die Mobile-App-Integration genau einen Push mit korrektem Navigationsziel am lokalen Testempfänger aus. Auch Wiederanlauf, fehlende Kapazität und Erholung nach veralteten Daten oder HTTP 503 wurden geprüft. Auf HA 2026.10.4 trat beim Beenden der Testumgebung ein Python-Absturz auf, der sich auch ohne die DHL-Integration reproduzieren ließ.
- Alle sechs [GitHub-Jobs für 0.8.0b3](https://github.com/TimMixedIt/dhl-packstation/actions/runs/52037203607) sind grün. Getestet wurden HA 2026.10.4 und 2026.11.1, Chromium, WebKit, hassfest und HACS. Das öffentlich heruntergeladene Installations-ZIP stimmt mit dem geprüften Release-Paket überein.
- Der integrierte Marketplace von HA 2026.11.1 fand den öffentlichen Repository-Eintrag, installierte 0.7.0, aktualisierte auf 0.8.0b3 und installierte anschließend wieder 0.7.0. Der Test nutzte den Marketplace-Installer einer isolierten Instanz.
- Isolierter Home Assistant Core 2026.11.1 mit persistenter Konfiguration und nachgestellten DHL-Antworten. Die frische Beta-Installation, das Update, der Neustart und der Rückweg bestanden. Alle sieben vorher vorhandenen Entitätszuordnungen und die Geräte-ID blieben gleich. Das HA-Frontend lieferte seine registrierten Kartenmodule per HTTP aus. Ein simuliertes HTTP 503 setzte die Fachzahlen auf „nicht verfügbar“, und nach Wiederherstellung erschienen sie erneut. Der Abfahrtsalarm blieb über den Neustart gespeichert und wurde vor dem Rückweg gestoppt.
- Live-Stichprobe beim DHL-Standortfinder für [Packstation 189](https://www.dhl.de/int-postfinder/webservice/rest/v1/locationByPrimaryKeyPF/1-67141189), [Poststation 701](https://www.dhl.de/int-postfinder/webservice/rest/v1/locationByPrimaryKeyPF/1-53879701) und [DeinFach 606](https://www.dhl.de/int-postfinder/webservice/rest/v1/locationByPrimaryKeyPF/13-27777606). Alle drei Antworten enthielten vier Fachzahlen inklusive gemeldeter Nullwerte, einen Quellzeitstempel und sieben Auslastungswerte.
- 29.12.2026, Beta 0.8.1b2 auf einem echten iPhone: Die Meldung zu einer Suche ohne Treffer kam an, und **Erneut suchen** startete die Suche neu.
- 29.12.2026, DHL-Standortfinder: DeinFach 27777/606 wird weiter als `DEIN_FACH` mit Fachzahlen und Quellzeitstempel gemeldet. Die PLZ-Suche lieferte keinen myflexbox-Standorttyp.
