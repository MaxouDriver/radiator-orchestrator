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
