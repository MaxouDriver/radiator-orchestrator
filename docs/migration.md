# Migration depuis les automatisations

Objectif : ne jamais avoir deux systèmes qui commandent le même radiateur,
et pouvoir revenir en arrière en une minute.

## Étape 0 — Préparer (rien ne change)

1. Installer Versatile Thermostat et Radiator Orchestrator, redémarrer.
2. Configurer l'orchestrateur (capteurs) et ses zones, **mais sans VTherm
   actif** : les zones peuvent pointer vers les VTherm créés et laissés en
   mode *Arrêt*.
3. Laisser « Appliquer aux thermostats » **éteint**.

## Étape 1 — Observer (quelques jours)

Comparer la **consigne effective** de chaque zone avec l'ancien capteur
`sensor.radiator_effective_target` et sa raison avec
`sensor.radiator_decision` (helper supprimé le 2026-12-14, remplacé par la
synthèse de l'orchestrateur sur le tableau de bord). Les écarts attendus :

| Écart | Pourquoi |
| --- | --- |
| Consigne par pièce au lieu d'une seule | L'ancien capteur affichait le maximum des pièces |
| Plancher hors-gel | Nouveau |
| Bonus solaire | Nouveau, désactivé par défaut |

## Étape 2 — Basculer une pièce (le sèche-serviettes)

1. Retirer `select.seche_serviette_pilot_wire_mode` de la liste `rooms` de
   l'automatisation « Radiator control » (et de « Radiators power estimated »
   si besoin).
2. Mettre le VTherm du sèche-serviettes en *Chauffe*.
3. Sur l'orchestrateur : « Pilotage actif » **éteint** pour les trois autres
   zones, puis « Appliquer aux thermostats » **allumé**.
4. Brancher la puissance max de VTherm sur l'orchestrateur, en **réduisant le
   budget** de la puissance des radiateurs encore pilotés par l'automatisation,
   ou garder une valeur fixe prudente pendant cette étape.

## Étape 3 — Les autres pièces

Une par une, même procédure. Quand la dernière est basculée :

- désactiver (sans supprimer) « Radiator control », et les capteurs
  `Radiator effective target` / `Radiator decision` ;
- garder « Radiator Tempo sync » : il alimente `input_select.tempo_today`
  et `tempo_tomorrow` que l'orchestrateur lit ;
- « Radiator away return » est remplacé par l'entité *Absent jusqu'au*.

## Revenir en arrière

1. « Appliquer aux thermostats » → **éteint**.
2. Mettre les VTherm en *Arrêt*.
3. Réactiver « Radiator control » (et remettre la pièce dans sa liste).

L'ancien système reprend la main au plus tard 5 minutes après.
