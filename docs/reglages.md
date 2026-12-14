# Réglages

Tous les réglages courants sont des **entités** : ils se changent depuis un
tableau de bord, sans recharger l'intégration, et survivent aux redémarrages.

## Appareil « Radiator Orchestrator » (le hub)

### Contrôle

| Entité | Rôle | Défaut |
| --- | --- | --- |
| `switch` Appliquer aux thermostats | Off = observation : calcule sans rien envoyer | off |
| `switch` Piloter le chauffage VMC | Off = le chauffage VMC est calculé mais jamais commuté. N'agit que si « Appliquer aux thermostats » est aussi allumé | off |
| `select` Mode | Normal / Absent | Normal |
| `datetime` Absent jusqu'au | Retour automatique en Normal à cette heure | vide |

### Capteurs (lecture)

| Entité | Contenu |
| --- | --- |
| Puissance max pour Versatile Thermostat | À donner à VTherm comme capteur de puissance max |
| Budget radiateurs | Budget en W ; attributs : raison, jour rouge, préchauffage, surplus solaire, couleur Tempo du jour, puissance mesurée des radiateurs |
| Synthèse | Une ligne lisible ; attributs : alertes, dernières actions |
| Consommation hors radiateurs | Désactivée par défaut, utile pour vérifier le calcul |
| Chauffage VMC | `on` / `off` / `unchanged` (mode manuel) ; attributs : raison, surplus vu, pilotage. Présent seulement si le relais est configuré |
| Départ de la relance du matin | Heure où la nuit se termine (première pièce) ; attributs : vitesse de chauffe prévue (°C/h), gain appris, heure par pièce |

### Réglages (catégorie configuration)

| Entité | Défaut | Sens |
| --- | --- | --- |
| Budget complet | 3500 W | Heures creuses, préchauffage, rattrapage |
| Budget lissé (heures pleines) | 1000 W | 6h-22h hors rattrapage |
| Limite de surcharge | 5200 W | Jamais dépassée par la puissance max ; au-delà pendant 30 s, coupure des radiateurs |
| Puissance de l'abonnement | 6000 W | Affichée sur le panneau (le compteur disjoncte au-delà) ; la limite de surcharge reste en dessous pour garder une marge |
| Consommation supposée si réseau inconnu | 1500 W | Repli |
| Température absence | 12,5 °C | Mode Absent |
| Réduit de nuit | 2 °C | |
| Début / fin de nuit | 20 h / 5 h | Ignorés si un planning confort est configuré. Avec la relance du matin, la fin de nuit est l'heure **au plus tard** |
| Relance du matin selon la température extérieure | on | Finit la nuit assez tôt pour être à la consigne à 6 h (début des heures pleines). Sans température extérieure configurée, la nuit finit à l'heure fixe |
| Relance du matin : départ au plus tôt | 3 h | Heures avant 6 h : jamais avant 3 h du matin par défaut |
| Relance du matin : coefficient de pertes | 0,04 °C/h par °C | Combien la chauffe ralentit par degré d'écart entre consigne et extérieur |
| Décalage jour rouge Tempo | 2,5 °C | Baisse en pointe rouge, hausse en préchauffage |
| Marge priorité PAC | 1 °C | Quand la source prioritaire est active |
| Écart de rattrapage | 0,5 °C | Déclenche le budget complet en heures pleines, s'il dure 5 minutes (une seule mesure basse du capteur ne suffit pas). Seules les heures pleines comptent : un écart venu de la nuit attend aussi 5 min après 6 h |
| Fin du rattrapage à moins de | 0,2 °C | Le rattrapage s'arrête quand toutes les pièces sont à moins de cet écart (le TPI de VTherm s'arrête souvent un peu sous la consigne) |
| Rattrapage : durée max en heures pleines | 45 min | Au-delà, retour au budget lissé ; pas de nouveau rattrapage tant que l'écart ne s'est pas refermé |
| Relance du matin : viser au-dessus de la consigne | 0,3 °C | Avant 6 h, la consigne de relance est majorée : le TPI chauffe à fond jusqu'au bout, son ralentissement final se fait en heures creuses |
| Plancher hors-gel | 10 °C | Aucune consigne en dessous |
| Bonus solaire | 1 °C | Hausse quand le soleil chauffe gratuitement |
| Surplus solaire minimum | 300 W | En dessous, le solaire est ignoré |
| Durée de respect d'un réglage manuel | 2 h | |
| Puissance du chauffage VMC | 600 W | Sa consommation, comptée dans le surplus quand il tourne |
| Chauffage VMC : allumer sous | 21 °C | |
| Chauffage VMC : éteindre au-dessus de | 21,5 °C | |
| Chauffage VMC : surplus minimal | 450 W | Injection (sa propre consommation comprise) qui doit durer 5 min avant l'allumage |
| Économie Tempo | on | Off = Tempo ignoré |
| Priorité solaire | off | |

## Appareil par pièce (zone)

| Entité | Rôle |
| --- | --- |
| `number` Consigne confort | La température voulue en temps normal |
| `switch` Pilotage actif | Off = l'orchestrateur laisse ce thermostat tranquille |
| `sensor` Consigne effective | Ce qui est envoyé au VTherm ; attributs : composantes, écart, en attente |
| `sensor` Raison | Le pourquoi, en une ligne |

## Options de l'intégration (capteurs lus)

*Paramètres → Appareils et services → Radiator Orchestrator → Configurer.*

| Option | Obligatoire | Exemple chez Maxime |
| --- | --- | --- |
| Puissance réseau (+ soutirage, − injection) | oui | `sensor.grid_power` |
| Puissance totale des radiateurs | conseillé | `sensor.radiators_power` |
| Couleur Tempo du jour / de demain | conseillé | `input_select.tempo_today` / `tempo_tomorrow` |
| Planning confort | non | une entité `schedule` |
| Source de chaleur prioritaire active | non | un `binary_sensor` template « PAC autorisée » (voir ci-dessous) |
| Tendance de température | non (solaire) | `sensor.perte_par_heure` |
| Batterie en charge depuis le réseau | conseillé si batterie | `sensor.battery_power_from_grid` |
| Température extérieure | conseillé | `sensor.gw1200a_outdoor_temperature` (un `weather` marche aussi) |
| Relais du chauffage VMC | non | `switch.sonoff_100242908f_1` |
| Température de la pièce du chauffage VMC | avec le relais | `sensor.lanyard_mini_hygrometer_2150_temperature` |
| Mode manuel du chauffage VMC | non | `input_boolean.vmc_heater_manual_mode` |

**Source prioritaire : « autorisée », pas « en marche ».** La pompe à chaleur
s'arrête dès qu'elle atteint sa consigne + 0,5 °C. Si l'entité suit son état
(`climate` en `heat`), la marge disparaît à chaque pause et les radiateurs
prennent le relais, ce que la marge doit justement empêcher. Donner plutôt
une entité vraie tant que la pompe a le droit de chauffer, par exemple :

```jinja
{{ is_state('input_boolean.auto_heating', 'on')
   and states('climate.home_climate') not in ['unavailable', 'unknown']
   and today_at('05:00') <= now() < today_at('21:00') }}
```

Couleurs Tempo acceptées : `Blue/White/Red`, `bleu/blanc/rouge`, `1/2/3`,
`TEMPO_BLEU/...` (majuscules indifférentes).

Si les capteurs Tempo donnent la date de leur couleur (attribut `date`, comme
[Jour Tempo](https://github.com/jourtempo/ha-jourtempo)), l'orchestrateur range
chaque couleur sur son jour calendaire. C'est nécessaire pour les intégrations
qui suivent le jour Tempo de 6 h à 6 h : entre minuit et 6 h, leur « aujourd'hui »
est encore la couleur de la veille. Sans attribut `date`, les deux capteurs sont
lus comme « aujourd'hui » et « demain » du calendrier.

## Options d'une zone

*Ajouter une zone* ou ⋮ → *Reconfigurer* sur la zone.

| Option | Sens |
| --- | --- |
| Nom de la pièce | |
| Versatile Thermostat de la pièce | L'entité `climate` VTherm à piloter |
| Sonde de la pièce | Facultatif. Si renseignée, sa fraîcheur est vérifiée (alerte au-delà d'1 h sans nouvelle valeur) |
| Puissance du radiateur | Pour le calcul solaire |
| Fin du réduit de nuit en avance | Minutes, pour un radiateur à inertie |
