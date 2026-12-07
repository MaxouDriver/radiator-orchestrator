# Dépannage

## « Pourquoi ce radiateur chauffe / ne chauffe pas ? »

1. **Consigne effective** de la pièce et son attribut `components` : la
   consigne visée et d'où elle vient.
2. **Raison** de la pièce : en une ligne.
3. **Budget radiateurs** : si la pièce est sous sa consigne mais froide, le
   budget est peut-être plein (un seul radiateur à la fois en heures pleines).
4. Ensuite c'est VTherm qui décide du moment : regarder son attribut
   `power_percent` (TPI) et son état de délestage (preset caché `power`).

## La synthèse affiche une alerte

| Alerte | Cause | Effet |
| --- | --- | --- |
| `Grid power unknown` | Capteur réseau indisponible ou sans nouvelle valeur depuis 5 min | Budget lissé, puissance max = consommation supposée + budget |
| `No fresh temperature for X` | Sonde absente ou figée (> 1 h) | La pièce n'est pas comptée pour le rattrapage ; VTherm passe lui-même en mode sécurité |
| `Tempo colour of today unknown` | Source Tempo indisponible | Pas de baisse jour rouge ; vérifier « Radiator Tempo sync » |

Les alertes de capteurs créent aussi un problème dans *Paramètres →
Réparations*, qui disparaît tout seul quand tout revient.

## Une pièce est « Held (manual) »

Quelqu'un a changé la consigne du VTherm directement. L'orchestrateur la
respecte pendant la durée réglée. Pour reprendre tout de suite : éteindre puis
rallumer « Pilotage actif » de la pièce.

## Partager un problème

*Paramètres → Appareils et services → Radiator Orchestrator → ⋮ →
Télécharger les diagnostics* : contient toutes les entrées, les réglages et la
dernière décision.

## Suivre l'historique des décisions

Chaque consigne envoyée émet l'événement `radiator_orchestrator_decision`.
Pour le voir : *Outils de développement → Événements → écouter*
`radiator_orchestrator_decision`, ou une automatisation qui l'écrit dans le
journal.
