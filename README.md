# EARCH.cz – Magazín RSS

Automaticky generovaný RSS 2.0 feed pre Feedly. Spája články z kategórií Architektura, Technologie, Design, Novinky a názory a Události. Katalóg ani EARCH.tv sa do feedu nezaraďujú.

Na webe je Magazín nadradená položka navigácie, nie samostatná rubrika s vlastným výpisom. Skript preto kombinuje jeho podsekcie a zároveň kontroluje úvodnú stránku, ktorá mieša najnovší redakčný obsah.

## Aktivácia

1. V tomto repozitári otvor **Settings → Pages**.
2. V časti **Build and deployment** nastav **Source: GitHub Actions**.
3. Otvor kartu **Actions**, vyber workflow **Update EARCH.cz RSS feed** a spusti **Run workflow**.
4. Po úspešnom dokončení bude RSS dostupný na adrese:

   `https://rollandko.github.io/Earch-rss/feed.xml`

5. Vo Feedly zvoľ **Follow Sources / Add Content**, vlož túto URL a pridaj feed do svojej kategórie.

Workflow sa automaticky spúšťa každé štyri hodiny (čas v UTC). Aktualizáciu môžeš kedykoľvek vyvolať aj ručne cez **Actions → Run workflow**.

## Lokálne spustenie

```bash
python -m pip install -r requirements.txt
python src/build_feed.py
```

Výsledný súbor vznikne v `public/feed.xml`.

## Poznámka

EARCH.cz môže zmeniť HTML štruktúru alebo adresy článkov. Ak sa feed prestane obnovovať, pozri log posledného behu v karte **Actions**. Skript nezverejní prázdny feed, ak sa nepodarí načítať žiadne články.