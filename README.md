# Radiator Orchestrator

Chef d'orchestre pour radiateurs électriques pilotés par **Versatile Thermostat**
dans Home Assistant.

- **Versatile Thermostat (VTherm)** régule chaque pièce : il décide quand le
  radiateur chauffe (cycles TPI), gère son mode sécurité et la détection de
  fenêtre ouverte, et coupe des radiateurs quand la maison dépasserait sa
  « puissance max ».
- **Radiator Orchestrator** décide **ce que chaque pièce doit viser** (consigne)
  et **combien de puissance les radiateurs peuvent utiliser ensemble** (la
  « puissance max » lue par VTherm), en tenant compte de :
  - **Tempo EDF** : consigne baissée un jour rouge (06h-22h), préchauffage
    pendant les heures creuses qui précèdent ;
  - **la nuit** (heures fixes ou entité planning de Home Assistant), avec
    avance par pièce pour les radiateurs à inertie ;
  - **l'absence**, avec date de retour automatique ;
  - **une source de chaleur prioritaire** (pompe à chaleur) : les radiateurs
    ne font qu'appoint ;
  - **un budget de puissance** : lissé en heures pleines (un radiateur à la
    fois pour que le solaire et la batterie suivent), complet en heures
    creuses ou en rattrapage ;
  - **le solaire** (désactivé par défaut) : le surplus est stocké sous forme de
    chaleur quand la maison se refroidit.
- Il pilote aussi, en option, un **chauffage VMC** sur relais (sans
  thermostat) : allumé sur surplus solaire en heures pleines, éteint quand la
  pièce est chaude ou que le surplus disparaît (voir
  [Comment il décide](docs/comment-il-decide.md#5-le-chauffage-vmc)).

Chaque décision est expliquée : une consigne effective et une raison par
pièce, une synthèse lisible, un événement `radiator_orchestrator_decision`
à chaque changement, un téléchargement de diagnostic.

> **Mode observation par défaut.** Tant que l'interrupteur « Appliquer aux
> thermostats » est éteint, l'orchestrateur calcule et explique, mais ne
> touche à aucun thermostat.

## Documentation

| Page | Contenu |
| --- | --- |
| [Comment il décide](docs/comment-il-decide.md) | Le calcul des consignes et du budget, pas à pas |
| [Réglages](docs/reglages.md) | Chaque entité et chaque option |
| [Configurer Versatile Thermostat](docs/versatile-thermostat.md) | Comment brancher VTherm sur l'orchestrateur |
| [Migration](docs/migration.md) | Passer d'automatisations à l'orchestrateur, et revenir en arrière |
| [Dépannage](docs/depannage.md) | Que faire quand quelque chose semble faux |
| [Feuille de route](docs/feuille-de-route.md) | Ce qui viendra ensuite |

## Installation

1. Marketplace (HACS) → menu ⋮ → *Dépôts personnalisés* → ajouter
   `MaxouDriver/radiator-orchestrator`, catégorie *Intégration*.
2. Installer, redémarrer Home Assistant.
3. *Paramètres → Appareils et services → Ajouter une intégration →
   Radiator Orchestrator*, puis *Ajouter une zone* pour chaque pièce.

Prérequis : Home Assistant 2025.3 ou plus récent, Versatile Thermostat installé.

## Carte de tableau de bord

L'intégration fournit sa propre carte : rien à ajouter dans les ressources
du tableau de bord. *Modifier le tableau de bord → Ajouter une carte →*
chercher « Radiator Orchestrator », ou en YAML :

```yaml
type: custom:radiator-orchestrator-card
```

Elle réunit au même endroit :

- le mode **À la maison / Absent**, avec un retour automatique en un geste
  (ce soir, demain, dans 3 ou 7 jours, sans date) ;
- la couleur **Tempo**, la période et la **puissance des radiateurs**
  comparée au budget ;
- **Toute la maison − / +** : décale la consigne confort de chaque pièce
  pilotée de 0,5 °C ;
- **une ligne par pièce** : consigne confort − / +, ce que fait le radiateur
  (chauffe, à température, en attente car budget plein), la consigne
  réellement envoyée et pourquoi (nuit, jour rouge...), et l'interrupteur
  *Piloté*.

La carte ne modifie que les entités de l'orchestrateur, jamais les
thermostats eux-mêmes : changer une consigne directement sur un VTherm
serait pris pour un réglage manuel.

Options (facultatives) : `title` (défaut « Chauffage ») et `hub`, le nom
de l'appareil hub s'il y en a plusieurs.

Après une mise à jour de l'intégration, si l'ancienne carte reste affichée,
rechargez la page (le navigateur la garde parfois en cache).

## Panneau « Chauffage »

L'intégration ajoute aussi un panneau **Chauffage** dans la barre latérale :
tout ce que fait l'orchestrateur, sans rien à ouvrir ni à cliquer.

- **L'état en une phrase** (heures pleines, rattrapage, absence...) et les
  couleurs Tempo d'aujourd'hui et de demain.
- **Quatre chiffres** : température de la maison, puissance des radiateurs
  face au budget, consommation du réseau face à l'abonnement (avec le seuil
  de coupure), heure de la prochaine relance.
- **Les dernières 24 h** : température et consigne envoyée, heures creuses,
  puissance des radiateurs, budget, pics du réseau, seuil de coupure et
  puissance de l'abonnement, avec les décisions marquées sur la courbe.
- **La relance du matin** : fenêtre de départ, heure de chaque pièce, le
  calcul (écart, vitesse, durée) et le bilan des derniers matins
  (température à 6 h, consigne atteinte à quelle heure, minutes de
  rattrapage en heures pleines).
- **Les pièces** : état du radiateur, température, consigne envoyée et
  pourquoi.
- **Le journal des décisions** et la **protection de l'abonnement** (pic des
  24 h, coupures de surcharge).

Le même contenu existe en carte, pour un tableau de bord :

```yaml
type: custom:radiator-orchestrator-overview-card
```

Les données viennent de l'intégration elle-même (un journal tenu toutes les
5 minutes, conservé au redémarrage) ; au premier démarrage, les heures
précédentes sont reconstituées depuis les statistiques de Home Assistant.

## Développement

Le moteur de décision (`custom_components/radiator_orchestrator/engine.py`)
n'importe pas Home Assistant ; il se teste seul, avec **Python 3.13**
(la version de Home Assistant et de la CI ; `StrEnum` exige au moins 3.11) :

```bash
uv run --no-project --python 3.13 --with pytest python -m pytest -q
```

ou, dans un environnement Python 3.13 :

```bash
pip install pytest
pytest
```

Les tests décrivent des scénarios concrets (jour rouge à 7h, nuit du
changement d'heure, capteur réseau absent, surplus solaire...).
