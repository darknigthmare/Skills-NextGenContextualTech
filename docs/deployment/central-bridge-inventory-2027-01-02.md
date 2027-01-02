# État du déploiement du pont NextGen central

Audit en lecture seule, vérifié le **2 janvier 2027 à 13:32:03 (Europe/Paris)**, soit **12:32:03 UTC**.

## Périmètre et comptage

Titre exact : **Codex et Claude Code – centraliser NextGen et conserver le mode hors ligne**.

Recherche : `user:darknigthmare is:pr "centraliser NextGen" in:title`. Les deux pages de recherche ont renvoyé **100 + 39 = 139 PR distinctes**, toutes au titre exact, avec `incomplete_results=false` sur les deux réponses. Les autres synchronisations de skills et les PR GameFactory sans ce titre sont exclues.

| État | Nombre |
| --- | ---: |
| Fusionnées | **132** |
| Ouvertes | **7** |
| Fermées sans fusion | **0** |
| Total | **139** |

## Confirmations demandées

- [Dead-World #6](https://github.com/darknigthmare/Dead-World/pull/6) : fusionnée le **1 janvier 2027 à 17:47:05 UTC** (18:47:05 à Paris).
- [Yautja / yautja-la-longue-chasse #501](https://github.com/darknigthmare/yautja-la-longue-chasse/pull/501) : fusionnée le **1 janvier 2027 à 17:49:28 UTC** (18:49:28 à Paris). Commit de fusion : `030a393d847106aa261f73dbd60b7f14c5bd21e3`.

## Sept PR encore ouvertes

Toutes sont non draft et GitHub expose `mergeable=true`. Cela établit l'absence de conflit de fusion détecté, pas l'approbation de toutes les règles de branche.

| Dépôt / PR | État GitHub | Vérifications observées sur le HEAD | Déploiement |
| --- | --- | --- | --- |
| [silent-hill-halo-of-flesh #16](https://github.com/darknigthmare/silent-hill-halo-of-flesh/pull/16) | unstable | Échecs `test`, `browser`, `New artwork over HTTP`; 1 succès; CodeRabbit ignoré | Vercel en échec, quota, message « retry in 24 hours » daté du 1 janvier |
| [resident-evil-bow-protocol #34](https://github.com/darknigthmare/resident-evil-bow-protocol/pull/34) | unstable | 126 check runs : 101 succès, 12 échecs, 13 ignorés. Échecs dans `provenance`, `verify`, `current` et `Current tooling and engine, published R34 receipts` | Deux contextes Vercel en échec, quota, messages datés du 1 janvier |
| [good-morning-hollowbrook #11](https://github.com/darknigthmare/good-morning-hollowbrook/pull/11) | clean | `test-build-e2e` réussi; commentaire de preview réussi; CodeRabbit neutre pour quota | Vercel réussi le **2 janvier à 11:33:49 UTC** |
| [jawa-the-duskmen #11](https://github.com/darknigthmare/jawa-the-duskmen/pull/11) | unstable | Échec `chromium`; CodeRabbit neutre pour quota | Vercel en échec, quota, message « retry in 5 minutes » daté du 1 janvier |
| [AngelOfTheDead #12](https://github.com/darknigthmare/AngelOfTheDead/pull/12) | unstable | Un check `smoke` échoué et un autre réussi; CodeRabbit neutre pour quota | Vercel en échec, quota, message daté du 1 janvier |
| [multiverse-breach #40](https://github.com/darknigthmare/multiverse-breach/pull/40) | unstable | Échec `production-build`; 6 succès; CodeRabbit ignoré | Vercel en échec, quota, message daté du 1 janvier |
| [Yautja-hive-warriors #21](https://github.com/darknigthmare/Yautja-hive-warriors/pull/21) | unstable | `Chromium browser and complete test suite` annulé; 2 succès; CodeRabbit ignoré | Vercel en échec, quota, message daté du 1 janvier |

**good-morning-hollowbrook #11 est la seule PR ouverte sans échec ni annulation observés dans les checks et statuts interrogés.** Son contrôle CodeRabbit neutre ne constitue pas une revue approuvée. Aucune fusion n'a été tentée.

Les six autres PR ont des statuts Vercel en échec ainsi que des checks CI en échec ou annulés. Les messages de quota sont des résultats historiques du 1 janvier : ils ne prouvent pas qu'un nouveau lancement échouerait encore. Cet audit n'a lancé aucun job ni déploiement.

## Sources de preuve

- [Recherche API, page 1](https://api.github.com/search/issues?q=user%3Adarknigthmare%20is%3Apr%20%22centraliser%20NextGen%22%20in%3Atitle&per_page=100&page=1) — 100 résultats, total déclaré 139, résultat complet.
- [Recherche API, page 2](https://api.github.com/search/issues?q=user%3Adarknigthmare%20is%3Apr%20%22centraliser%20NextGen%22%20in%3Atitle&per_page=100&page=2) — 39 résultats, même total déclaré, résultat complet.
- Détails des PR : endpoints `GET /repos/darknigthmare/<repo>/pulls/<number>` listés dans le JSON.
- Checks : `GET /repos/darknigthmare/<repo>/commits/<head_sha>/check-runs?per_page=100`, avec page 2 récupérée pour Resident Evil (126/126 identifiants distincts).
- Statuts : `GET /repos/darknigthmare/<repo>/commits/<head_sha>/status?per_page=100`.

Le JSON associé conserve les **139 URL**, leurs états et dates, les sept **SHA HEAD**, les liens de jobs non réussis, les décomptes de conclusions et tous les contextes de statut. Aucun check de même nom n'a été fusionné avec un autre.

## Limites

Les règles de protection et revues obligatoires n'ont pas été auditées. Les annotations de checks ne sont pas accessibles via le connecteur GitHub utilisé : l'endpoint `/check-runs/{id}/annotations` est rejeté avec `HTTP 400 INVALID_ARGUMENT`. Les échecs sont constatés; leur origine n'est pas attribuée au pont NextGen. Les dépôts sans PR au titre exact ne font pas partie de cette preuve de couverture.

## Suite proposée pour le suivi du déploiement

Conserver le statut **132/139 fusionnées, 7 restantes** dans le suivi central. Préparer séparément la résolution des checks échoués/annulés et des statuts Vercel, puis réévaluer les règles de fusion à partir de résultats actuels. Aucune écriture GitHub, relance, modification ou fusion n'a été réalisée pendant cet audit.

