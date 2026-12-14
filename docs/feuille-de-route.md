# Feuille de route

## v0.1

Reprise de la logique des automatisations existantes, propre et explicable :
Tempo, nuit, absence, priorité PAC, budget lissé / complet / rattrapage,
puissance max pour VTherm, observation, respect des réglages manuels,
plancher hors-gel, modes dégradés. Priorité solaire disponible mais
désactivée par défaut.

## v0.2

**Carte de tableau de bord** fournie par l'intégration (voir le README) :
mode, retour d'absence, Tempo et budget, consignes par pièce et pour toute
la maison.

## v0.3

**Relance du matin selon la température extérieure**, apprise matin après
matin ; rattrapage plafonné en heures pleines ; coupure de surcharge.

## v0.4

**Panneau « Chauffage »** (et carte équivalente) : dernières 24 h,
relance du matin et bilan des matins, pièces, décisions, protection de
l'abonnement.

## Ensuite

- **Relance selon la prévision** : utiliser la température prévue pour la
  nuit plutôt que la température actuelle pour annoncer l'heure de relance.

- **Carte, suite** : boost temporaire d'une pièce, éditeur visuel des
  options, alertes en français.

- **Solaire, version fine** : lisser le surplus (moyenne glissante) pour ne
  pas réagir à un nuage ; tenir compte de l'état de charge de la batterie
  (la remplir d'abord ou chauffer d'abord) ; prévision de production.
- **Anticipation** : apprendre la vitesse de montée en température de chaque
  pièce (°C/h selon l'extérieur) pour démarrer le préchauffage Tempo au bon
  moment plutôt qu'à 22h.
- **Une sonde par pièce** : déjà supporté ; ajouter une vue comparant les
  pièces.
- **Pompe à chaleur** : la piloter depuis l'orchestrateur (aujourd'hui seule
  son activité est lue), avec les mêmes règles Tempo.
- **Publication** sur la Marketplace (catalogue par défaut).
