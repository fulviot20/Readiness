# Readiness – roadmap

Obiettivo di lungo periodo: un'app completa per l'atleta endurance, alternativa a Bevel / Whoop / Fitbit su Android.
Si procede un punto alla volta; quando uno è fatto si spunta.

## Funzioni che mancano rispetto a Bevel, Whoop e Fitbit
- [x] 1. Diario delle abitudini con correlazioni (alcol, caffè tardi, cena pesante, schermi a letto, stress…): dopo qualche settimana l'app mostra quanto ciascuna pesa su recupero e sonno
- [x] 2. Coach del sonno: debito di sonno nel tempo, regolarità degli orari, grafico delle fasi lungo la notte
- [x] 3. Grafici della giornata: frequenza cardiaca, stress e "riserva di energia" ora per ora
- [x] 4. Report mensili e trend lunghi, spiegati a parole
- [x] 5. Riquadro Calories di Today che apre direttamente il diario alimentare
- [ ] 6. Validazione dello score (periodo di test in corso da novembre 2026) — strumenti pronti in Settings → Score check; si spunta quando arriva il verdetto (30 sedute con feel e 4 settimane)

## Verso un prodotto condivisibile
- [x] 7. Codice più ordinato: dividere il file unico dell'app in moduli, test automatici
- [ ] 8. Server vero e account (multiutente), senza dipendere da GitHub Actions / ntfy
- [ ] 9. App nativa Android e widget per la schermata Home — widget fatto (app "Readiness Widget", cartella android/, costruita dal workflow Android e scaricabile dalla release "widget"); resta da decidere se portare tutta l'app dentro un contenitore nativo (serve un file di verifica sul dominio fulviot20.github.io)

## Miglioramenti proposti (novembre 2026)
- [x] 10. Insight del mattino: una o due frasi AI su Today che collegano score, segnali, journal di ieri e seduta di oggi (una richiesta al giorno con la tua chiave, condivisa tra i dispositivi)
- [x] 11. Seduta del giorno in due versioni, come proposta (mai obbligo): "Full" com'è pianificata e "Short" ricavata dalla sua struttura (una ripetuta in meno, o un quarto di tempo in meno; fondo facile nei giorni molto bassi), con quale delle due si adatta allo score
- [x] 12. Fueling in bici e post-allenamento collegati al diario: modello fisiologico (fuel.py) che stima i carboidrati consumati dalle zone di potenza, dice quanto prendere in sella e quanto reintegrare dopo; se la seduta esce diversa dal piano, la differenza va nel recupero
- [x] 13. Promemoria intelligenti: notifica serale se il journal è vuoto, peso settimanale, check-in del mattino (ognuno solo se manca davvero, una volta sola, disattivabile in Settings)
- [x] 14. Sincronizzare anche piano alimentare e note tra telefono e computer: piano, alternative scelte e impostazioni (fuel, promemoria) seguono tutti i dispositivi
- [x] 15. Diario alimentare meno faticoso e più affidabile: range fisso per tipo di giornata al posto del target mobile, giornata tipo registrata in un tocco, correzione settimanale dalla bilancia

## Semplificazione (12/11/2026)
- [x] 16. Today a due pagine (Overview · Day): segnali, check-in, carburante e "score non torna?" stanno in un blocco "Signals, check-in & more" che si apre con un tocco; il journal è in fondo a Day
- [x] 17. Training a tre pagine (Week · Month · Fitness; le ore per sport sono dentro Month); Athlete a tre (Profile · Diary · Plan; bilancio e obiettivo peso sono in un blocco dentro Profile)
- [x] 18. Notifiche: icona piccola trasparente al posto del quadrato bianco; in Settings si vede quando è partita l'ultima notifica

## Cibo: il piano è il diario (12/11/2026)
- [x] 19. Spunta dei pasti dal piano nel Diary: per ogni pasto un tocco su As planned / Less / More / Other; le porzioni del piano vanno nel diario da sole (×1, ×0,75, ×1,3), "Other" apre l'aggiunta normale. Le spunte dicono anche quanto è stato seguito il piano, quindi alla pesata non serve più chiederlo
- [x] 20. Quando la bilancia sposta il range, la scheda del peso dice cosa cambia nel piatto (es. "Rice 80 → 70 g") invece di un numero di kcal
- [x] 21. AI: calorie prese dalle tabelle quando il cibo c'è (l'AI legge cibo, grammi e pasto; nella conferma compare "table"), contesto ridotto a ciò che serve alla domanda, niente micronutrienti nella registrazione (più veloce), modalità coach per le domande (ragiona un po', risponde con i tuoi numeri e i tuoi valori abituali), modelli stabili prima delle anteprime

## Cibo all'essenziale e Training potenziato (12/11/2026)
- [x] 22. Cibo sfoltito: tolti micronutrienti (e le richieste AI automatiche per calcolarli), bilancio settimanale e grafico del bilancio energetico; restano piano con spunte, diario, range, fueling, andamento del peso e obiettivo
- [x] 23. Power (Training → Fitness): CP e W′ stimati dalle uscite (best 3–20′ degli ultimi 90 giorni), andamento della CP, curva potenza-durata contro i 90 giorni prima, W/kg
- [x] 24. Durability (Training → Fitness): miglior 5′ e 20′ dopo 1000–4000 kJ, in % della potenza fresca
- [x] 25. Intensity (Training → Month): ore settimanali per fascia in % della CP, con l'intensive endurance (70–80%) in evidenza, 12 settimane
- [x] 26. Peso: toccando il riquadro Weight in Athlete si apre il foglio con grafico, inserimento, "cosa sta succedendo" (con le correzioni in grammi) e obiettivo Lose / Maintain / Gain con ritmo (la pagina Weight separata è stata tolta)
- [x] 27. Plan come centro del cibo: per oggi colazione, spuntini, pranzo (mensa), ride fuel e recupero, cena; spunte As planned / Less / More / Other su ogni pasto; "Make this my usual …" fissa un pasto (es. la colazione) con quantità modificabili, e gli altri pasti fanno spazio. Pagine: Profile · Plan · Diary
- [x] 28. Today → Score: segnali e check-in sempre visibili sotto i punteggi; l'allenamento del giorno (Full / Short) si vede in Training → Week

## Consolidare invece di aggiungere (15/11/2026)
- [x] 29. Training: calendario delle sedute, km tra due date, componenti con storico dei cambi, migliori sforzi (stagione, stagione scorsa, all time)
- [x] 30. Cibo tolto (piano, diario, range calorico, obiettivo di peso): restano fueling in bici e recupero, su Today e in ogni seduta, con la correzione dei carboidrati presi
- [x] 31. Giro di rifinitura: ogni tocco porta da qualche parte (controllo automatico su tutte le pagine e i fogli), testi ripuliti dai riferimenti al cibo
- [x] 32. L'app si aggiorna da sola quando esce una nuova versione; avviso quando i controlli automatici falliscono
- [ ] 6. Validazione dello score con i dati veri (in corso): feel su Intervals e note "Score doesn't feel right?" con costanza

## Target del giorno su Google Calendar (26/11/2026)
- [x] 33. Piano del mattino come quello su TrainingPeaks, ma da Intervals: evento giornaliero su Google Calendar con kcal, carboidrati (quanti in bici), proteine e grassi; ricalcolato a ogni giro (ogni 10'): segue la seduta reale (più dura o più facile del previsto), la giornata più o meno attiva, le sedute non fatte; tiene conto dell'obiettivo 59–61 kg (al massimo ~1 kg al mese) con il deficit spostato sui giorni facili (nutrition.py, gcal.py)
- [ ] 34. Calorie segnate da FatSecret nel consuntivo (serve l'account sviluppatore FatSecret)

## Cibo tracciato e app riordinata (06/12/2026)
- [x] 35. Navigazione: quattro schede (Today · Training · Food · Athlete). Training: Week · Calendar · Volume (intensità, ore, km) · Fitness · Trends; Gear (componenti con km) in Athlete, ben visibile, con avviso "due for a change"; i fitness markers solo in Athlete
- [x] 36. Food: diario per pasto (colazione, spuntini, pranzo, ride fuel, cena) contro il target del giorno di nutrition.py (kcal e macro, ride fuel incluso); cibi generici italiani (CREA/USDA), Open Food Facts per nome e codice a barre, cibi propri, quick kcal, pasti salvati in un tocco, "come ieri", scorrimento a sinistra per eliminare con annulla; sincronizzato per giorno tra i dispositivi; il consuntivo va nell'evento di Google Calendar
- [x] 38. Food a voce ("Say it"): detti il pasto a parole tue, l'IA lo scompone in ingredienti e grammi (porzioni di casa, olio realistico), le kcal vengono dalla tabella generica o dai tuoi cibi (stime IA segnate con ~); revisione con grammi modificabili, aggiunta in un tocco, "ricorda come …" per richiamare il piatto dicendone il nome
- [ ] 37. Dispendio reale stimato da cibo registrato + andamento del peso (dopo 3-4 settimane di diario): corregge il target se Garmin sovrastima
