# Configurer Versatile Thermostat

Un VTherm par radiateur, de type **sur un switch** (*over_switch*).

## Piloter un module fil pilote

Le module expose une entité `select` (par exemple
`select.radiateur_bureau_pilot_wire_mode`). VTherm accepte un `select` comme
équipement sous-jacent à condition de personnaliser les commandes :

- commande ON : `select_option/option:Comfort`
- commande OFF : `select_option/option:FrostProtection`

Les valeurs doivent correspondre **exactement** (majuscules comprises) aux
options de l'entité. Vérifier dans *Outils de développement → États*.

## Régulation

- Algorithme : **TPI** (cycle 10 à 15 min). Commencer avec les coefficients
  par défaut, puis ajuster.
- Sonde : celle de la pièce si elle existe, sinon la sonde du couloir.
  L'orchestrateur affichera clairement quelle sonde il utilise.
- Thermostat interne du radiateur : le régler **au-dessus** de la consigne la
  plus haute possible (préchauffage compris, ~22 °C), sinon il coupera avant
  VTherm.

## Gestion de la puissance (délestage)

Dans la configuration centrale de VTherm :

- capteur de puissance : la consommation de la maison (`sensor.grid_power`) ;
- capteur de puissance max : **`sensor.radiator_orchestrator_puissance_max_pour_versatile_thermostat`**
  (le nom exact dépend de la langue ; c'est l'entité « Puissance max pour
  Versatile Thermostat » du hub) ;
- puissance de chaque radiateur : sa puissance réelle (1000 W, 500 W...).

> Ne brancher la puissance max de VTherm sur l'orchestrateur **qu'au moment de
> passer en mode Appliquer**. En observation, garder une valeur fixe.

## Presets

L'orchestrateur envoie une **consigne** (`climate.set_temperature`), pas un
preset. Laisser le VTherm en mode *Chauffe*, sans preset actif. Les
fonctions propres à VTherm (fenêtre, présence, mouvement) restent
utilisables et passent par-dessus.
