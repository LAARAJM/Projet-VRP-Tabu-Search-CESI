# Optimisation de tournées de livraison (CVRP) – recherche tabou

Projet du bloc **Advanced Algorithms** – FISE Informatique A3, CESI Strasbourg (octobre – novembre 2026).
Travail d'équipe de 3 : chacun a développé une métaheuristique, puis nous les avons comparées dans les mêmes conditions. **Ma partie : la recherche tabou** ([`solution/solvers/tabu.py`](solution/solvers/tabu.py)).

*English summary below.*

## Le problème

Une entreprise de livraison doit décider chaque jour quel camion livre quels clients, et dans quel ordre, sans dépasser la capacité des camions. C'est le **Capacitated Vehicle Routing Problem (CVRP)** : il faut livrer tous les clients avec exactement *k* camions en minimisant la distance totale parcourue.

Nous avons :
- écrit le problème sous forme de **programme linéaire en nombres entiers** ;
- montré qu'il est **NP-difficile** (réduction depuis le problème du voyageur de commerce) : on ne peut donc pas trouver l'optimum en un temps raisonnable sur de grandes instances ;
- développé trois **métaheuristiques** (algorithme génétique hybride, recherche tabou, recuit simulé) et comparé leurs résultats sur des instances de référence.

## Ma recherche tabou en bref

| | |
|---|---|
| **Départ** | Méthode du balayage (*sweep*) : les clients sont triés par angle autour du dépôt et répartis en *k* groupes |
| **Mouvements** | *Relocate*, *swap*, *2-opt\**, *2-opt*, évalués en O(1) sur un voisinage granulaire (20 plus proches voisins) |
| **Liste tabou** | Les arcs supprimés sont interdits pendant 25 à 50 itérations, sauf s'ils donnent une nouvelle meilleure solution (critère d'aspiration) |
| **Capacité** | Surcharge autorisée pendant la recherche avec une pénalité adaptative, plus des mouvements de réparation |
| **Relance** | Après 500 itérations sans amélioration, on repart de la meilleure solution en déplaçant 10 % des clients au hasard |

## Résultats

Sur 20 instances de référence X (Uchoa et al., 2017, de 100 à 189 clients), 5 graines, 30 secondes par exécution :

- **100 exécutions sur 100 valides** ;
- **écart médian de 1,81 %** avec la meilleure solution connue ;
- toutes les instances sous l'objectif de 7 % ;
- 3,4 % d'écart après 5 secondes seulement.

Limite : sur 1 000 clients, 60 secondes ne suffisent pas (27,6 % d'écart, la recherche progresse encore). L'évaluation des mouvements en Python pur est le goulot d'étranglement.

![Écart par instance](docs/img/tabu-gap-per-instance.png)

Le détail (paramétrage, résultats par instance, qualité dans le temps) est dans [`docs/tabu-search.md`](docs/tabu-search.md) et dans le notebook [`02-tabu-search.ipynb`](notebooks/02-tabu-search.ipynb).

## Contenu du dépôt

| Dossier / fichier | Contenu |
|---|---|
| [`notebooks/01-modeling.ipynb`](notebooks/01-modeling.ipynb) | Définition du problème, programme linéaire, complexité |
| [`notebooks/02-tabu-search.ipynb`](notebooks/02-tabu-search.ipynb) | Ma recherche tabou : fonctionnement, réglage et analyse des résultats |
| [`notebooks/03-final-deliverable.ipynb`](notebooks/03-final-deliverable.ipynb) | Livrable final de l'équipe : comparaison des trois méthodes et étude expérimentale |
| [`solution/`](solution/) | Code Python : chargement des instances, validation indépendante des tournées, solveurs, banc d'essai |
| [`docs/tabu-search.md`](docs/tabu-search.md) | Fonctionnement et résultats de la recherche tabou |

## Lancer le projet

Python 3.12 ou plus récent :

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m solution
```

Sous macOS ou Linux, remplacez `.venv\Scripts\python.exe` par `.venv/bin/python`. Pour reproduire les résultats de la recherche tabou :

```sh
python -m solution solution/experiments/tabu-main-1.json
python -m solution solution/experiments/tabu-main-2.json
```

Les instances manquantes sont téléchargées automatiquement depuis CVRPLIB.

## Équipe

- **Mohamed Laaraj** – recherche tabou ([@LAARAJM](https://github.com/LAARAJM))
- **Joseph** – recuit simulé ([@joerodriguez](https://github.com/joerodriguez))
- **Zineb** – algorithme génétique hybride ([@farhanezineb534](https://github.com/farhanezineb534))

Les fichiers d'exemple de `solution/data/examples/` viennent de [PyVRP](https://github.com/PyVRP/PyVRP) (licence MIT).

---

## English summary

Team project (3 students) from the **Advanced Algorithms** block, CESI Strasbourg, 2026. We modelled the **Capacitated Vehicle Routing Problem** as an integer linear program, proved it NP-hard, and each built one metaheuristic. **My part is the tabu search** (`solution/solvers/tabu.py`): sweep start, relocate / swap / 2-opt\* / 2-opt moves on a granular neighbourhood, arc-based tabu list with aspiration, adaptive overload penalty and restarts.

On 20 X instances (100–189 customers), 5 seeds, 30 s per run: **all 100 runs valid, median gap 1.81 %** to the best known solution, every instance under the 7 % target. Main limit: too slow at 1,000 customers in pure Python.
