# Comment il décide

L'orchestrateur recalcule tout **chaque minute**, et quelques secondes après
chaque changement d'une entrée (couleur Tempo, puissance réseau, sonde,
planning, réglage). Le calcul est fait par `engine.py`, sans état caché : à
entrées égales, résultat égal.

## 1. La consigne de chaque pièce

On part de la **consigne confort** de la pièce (entité `Consigne confort`),
ou de la **température absence** si le mode est *Absent*. On ajoute ensuite,
dans cet ordre :

| Situation | Effet | Remarque |
| --- | --- | --- |
| Jour rouge Tempo, 06h-22h | − décalage Tempo (2,5 °C) | annule nuit et PAC |
| Heures creuses avant un jour rouge | + décalage Tempo (préchauffage) | 22h-24h la veille, 0h-6h le jour même |
| Nuit | − réduit de nuit (2 °C) | sauf jour rouge et préchauffage |
| PAC active | − marge PAC (1 °C) | sauf absence et jour rouge |
| Surplus solaire et maison qui se refroidit | + bonus solaire (1 °C) | si la priorité solaire est activée |
| Résultat sous le plancher hors-gel | remonté au plancher (10 °C) | toujours |

Chaque terme apparaît dans l'attribut `components` de la consigne effective,
et dans la raison : par exemple `Comfort 19.0°C + Night -2°C`.

**Couleur Tempo inconnue.** Une couleur inconnue ne déclenche jamais rien :
pas de baisse, pas de préchauffage. Une alerte apparaît si la couleur du jour
est inconnue.

**Nuit.** Par défaut de `Début de nuit` à `Fin de nuit` (20h → 5h). Si un
*planning confort* est configuré, la nuit est quand ce planning est *off*. Une
pièce peut finir sa nuit en avance (réglage de la zone, utile pour un radiateur
à inertie).

**Relance du matin.** Avec une température extérieure configurée, la fin de
nuit n'est plus fixe : chaque pièce part assez tôt pour être à sa consigne de
jour à 6 h, début des heures pleines. Durée prévue = écart à rattraper ÷
vitesse de chauffe + 15 min de marge, où vitesse = gain − pertes × (consigne −
extérieur). Plus il fait froid, plus la chauffe est lente, plus on part tôt.
Le départ reste entre `6 h − départ au plus tôt` (3 h) et `Fin de nuit` (5 h) ;
l'avance d'une pièce à inertie s'ajoute. Une fois la relance partie, elle ne
s'arrête plus même si la pièce se réchauffe vite. Le gain (2 °C/h au départ)
s'ajuste chaque matin sur la remontée mesurée, quand toutes les pièces
pilotées sont reparties ensemble jusqu'à leur consigne ; il est gardé entre
deux redémarrages.

## 2. Le budget des radiateurs

| Situation | Budget |
| --- | --- |
| Heures creuses (22h-6h) ou préchauffage | budget complet (3500 W) |
| Heures pleines, une pièce à 0,5 °C ou plus sous sa consigne pendant 5 minutes | budget complet (rattrapage), jusqu'à ce que toutes les pièces soient à moins de 0,2 °C de leur consigne, 45 min au plus ; ensuite plus de rattrapage tant que l'écart ne s'est pas refermé (sauf si une pièce tombe à 1,5 °C sous sa consigne) |
| Sinon, heures pleines | budget lissé (1000 W) |
| Priorité solaire et surplus plus grand que ce budget | le surplus |
| Puissance réseau inconnue ou figée (> 5 min) | budget lissé, avec alerte, de jour comme de nuit (VTherm lit le même capteur et ne peut plus délester, et le chauffe-eau tourne la nuit) |
| Réseau au-dessus de la limite de surcharge pendant 30 s | coupure : budget 0 et toutes les pièces pilotées au plancher hors-gel pendant 5 min |

Le bonus solaire n'est jamais compté dans le rattrapage : être sous une
consigne relevée par le soleil ne fait jamais tirer sur le réseau.

## 3. La puissance max donnée à Versatile Thermostat

VTherm coupe un radiateur quand *consommation de la maison + puissance du
radiateur > puissance max*. L'orchestrateur publie :

```
puissance max = consommation hors radiateurs + budget radiateurs
              (plafonnée à la limite de surcharge, 5200 W)
consommation hors radiateurs = puissance réseau − puissance des radiateurs
```

Ainsi les radiateurs, ensemble, ne dépassent pas le budget, et la maison
entière ne dépasse jamais la limite de surcharge.

**Batterie.** Si l'entité « Batterie en charge depuis le réseau » est
renseignée, sa puissance est retirée du budget complet (jamais en dessous de
0), et le budget lissé ne dépasse jamais ce qui reste. Exemple : batterie à
1200 W la nuit → radiateurs à 2300 W au lieu de 3500 W. Une entité inconnue
ou une batterie qui se décharge compte pour 0.

Si la puissance réseau est inconnue, on suppose une consommation hors
radiateurs fixe (`Consommation supposée si réseau inconnu`, 1500 W). De même
si la puissance des radiateurs est inconnue, ou figée : pas de nouvelle
valeur depuis 15 min alors qu'un VTherm chauffe (sinon les radiateurs
seraient comptés dans la consommation de la maison).

**Coupure de surcharge.** Si le réseau reste au-dessus de la limite de
surcharge 30 s (VTherm a eu le temps de délester), toutes les pièces
pilotées passent au plancher hors-gel et le budget à 0 pendant 5 min, sans
dépendre du délestage de VTherm. Seulement si les radiateurs tirent au moins
200 W : sinon couper ne changerait rien, une alerte le signale. Une coupure
n'est jamais prolongée, et elle ne déclenche pas de rattrapage ensuite. Les
pièces en attente d'un réglage manuel ne sont pas touchées. Les états de
coupure et de rattrapage survivent à un redémarrage.

> La documentation de VTherm le rappelle : son délestage **n'est pas une
> sécurité** (jusqu'à 20 s de réaction). Le disjoncteur reste la protection.

## 4. Appliquer

Si « Appliquer aux thermostats » est allumé, pour chaque pièce gérée :

- le thermostat VTherm doit être en mode *Chauffe* (sinon on n'y touche pas) ;
- si sa consigne diffère de plus de 0,05 °C, on envoie la nouvelle consigne ;
- un événement `radiator_orchestrator_decision` est émis (pièce, ancienne et
  nouvelle consigne, raison, budget).

**Réglage manuel respecté.** Si quelqu'un change la consigne d'un VTherm (carte,
appli, voix), la pièce passe en *Held (manual)* pendant `Durée de respect d'un
réglage manuel` (2 h). Rallumer « Pilotage actif » de la pièce annule
l'attente.

## 5. Le chauffage VMC

Un chauffage d'appoint sur relais, sans thermostat (600 W). Il ne tourne que
sur le surplus solaire, en heures pleines, avant le bonus solaire des
radiateurs : une fois allumé, sa consommation se voit sur le réseau et les
radiateurs n'ont que le reste.

- **Allumage** : pièce sous 21 °C et au moins 450 W injectés (sa propre
  consommation comprise) pendant 5 minutes, après 5 minutes de repos s'il
  vient d'être éteint.
- **Extinction** : pièce à 21,5 °C, ou plus de 300 W soutirés pendant
  5 minutes. Aussi en heures creuses, en mode Absent, pendant une coupure de
  surcharge, et si le réseau ou la température de la pièce sont inconnus.
- **Mode manuel** : quand l'entité de mode manuel est allumée, il n'y touche
  pas. Ses ordres portent un contexte parent, comme ceux d'une
  automatisation : le suivi du mode manuel ne les prend pas pour une personne.
- **Éteint par quelqu'un** : il le laisse éteint, puis le rallume au besoin
  après le repos et 5 minutes de surplus.

Il ne commute le relais que si « Piloter le chauffage VMC » **et**
« Appliquer aux thermostats » sont allumés. [Helm](https://github.com/MaxouDriver/Helm)
ne le pilote plus : pour lui, c'est une consommation comme une autre.

**Démarrage.** Après un redémarrage, l'orchestrateur attend 60 s que les
entités et les radiateurs soient revenus avant de calculer.
