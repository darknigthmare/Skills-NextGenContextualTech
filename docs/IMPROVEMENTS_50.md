# Les 50 améliorations — 3.0.0-rc.2

Édition du 2 janvier 2027. Les 50 ajouts sont implémentés dans le skill central et ses outils. Le tableau relie chaque apport à son code et à un test représentatif. Le registre machine contient les mêmes identifiants ; les résultats d’exécution restent une preuve distincte.

Les données de test sont des fixtures originales. Les estimations d’assets, déclarations de moteurs, indices source, mesures fournies et vérifications natives ne sont jamais présentés comme équivalents. Aucun gain de FPS dans les projets consommateurs n’est affirmé par ce lot.

## Contexte et décisions

| Nº | Amélioration et résultat | Code | Test représentatif |
| --- | --- | --- | --- |
| 01 | **Contrat de contexte versionné** — .nextgen.json conserve profils, décisions et sources avec validation stricte. | [project_config.py](../nextgen-contextual-tech/scripts/project_config.py) | [test_strict_version_and_unknown_fields](../tests/test_context_v3.py) |
| 02 | **Découverte des projets d’un monorepo** — Racines indépendantes, dépendances ignorées, liens non suivis et limites visibles. | [discover_projects.py](../nextgen-contextual-tech/scripts/discover_projects.py) | [test_discovery_excludes_dependencies_and_external_symlinks](../tests/test_context_v3.py) |
| 03 | **Versions et pipelines déclarés** — Lecture sourcée des manifestes Godot, Unity et Unreal sans inférer le pipeline actif. | [detect_project.py](../nextgen-contextual-tech/scripts/detect_project.py) | [test_godot_and_unity_versions_and_pipelines_remain_declarations](../tests/test_context_v3.py) |
| 04 | **Capacités avec provenance** — Disponible, bloqué et inconnu conservent source, raison et origine. | [project_config.py](../nextgen-contextual-tech/scripts/project_config.py) | [test_report_config_and_static_symbols_never_infer_hardware](../tests/test_context_v3.py) |
| 05 | **Priorité et portée du contexte** — Déclarations explicites avant configuration locale, puis inférence ; aucun héritage caché. | [project_config.py](../nextgen-contextual-tech/scripts/project_config.py) | [test_root_scope_does_not_inherit_parent_config](../tests/test_context_v3.py) |
| 06 | **Rejet des contradictions** — Profils inconnus, capacités contradictoires et configurations invalides échouent clairement. | [project_config.py](../nextgen-contextual-tech/scripts/project_config.py) | [test_conflicting_explicit_declarations_and_exclusions](../tests/test_context_v3.py) |
| 07 | **Exclusions justifiées** — Les choix refusés gardent leur motif et bloquent les technologies dépendantes. | [recommend.py](../nextgen-contextual-tech/scripts/recommend.py) | [test_exclusion_reason_survives_and_blocks_dependents](../tests/test_context_v3.py) |
| 08 | **Ordre des prérequis** — Plan d’exécution distinct du classement, dépendances et cycles contrôlés. | [recommend.py](../nextgen-contextual-tech/scripts/recommend.py) | [test_prerequisites_precede_higher_ranked_dependents](../tests/test_context_v3.py) |
| 09 | **Priorités explicites** — Bénéfice, confiance, effort et risque estimés séparément des gains mesurés. | [recommend.py](../nextgen-contextual-tech/scripts/recommend.py) | [test_priority_is_explicit_and_never_a_measured_gain](../tests/test_context_v3.py) |
| 10 | **Comparaison des audits** — Périmètres et scanners comparés ; une absence de données reste inconnue. | [compare_audits.py](../nextgen-contextual-tech/scripts/compare_audits.py) | [test_missing_scope_missing_row_or_incomplete_scans_stay_unknown](../tests/test_context_v3.py) |

## Assets et LOD

| Nº | Amélioration et résultat | Code | Test représentatif |
| --- | --- | --- | --- |
| 11 | **Ressources externes glTF locales** — Buffers et images résolus dans la racine autorisée, sans réseau ni échappement. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_escape_and_symlink_are_rejected_without_reading_target](../tests/test_assets_v3.py) |
| 12 | **Bounds mondiales et hiérarchie** — Transformations imbriquées, rotations, échelles négatives, cycles et scènes contrôlés. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_nested_translation_and_negative_scale](../tests/test_assets_v3.py) |
| 13 | **Géométrie binaire inspectée** — Positions finies, indices, strides et bounds vérifiés sur les buffers décodables. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_index_range_and_nonfinite_positions_are_detected](../tests/test_assets_v3.py) |
| 14 | **Mémoire des mipmaps** — Chaîne complète avec dimensions non puissances de deux et blocs DDS connus ; estimation explicite. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_dds_compressed_mips_and_cube_faces_are_accounted](../tests/test_assets_v3.py) |
| 15 | **Rôles et couleurs des textures** — Conflits sRGB/linéaire, alpha, UV et matériaux examinés sans imposer du PBR au stylisé. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_alpha_and_conflicting_color_roles](../tests/test_assets_v3.py) |
| 16 | **Intégrité des squelettes et poids** — Joints, inverse bind matrices, influences et poids normalisés vérifiés. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_invalid_joint_weight_sum_and_duplicate_influence](../tests/test_assets_v3.py) |
| 17 | **Intégrité des animations** — Temps croissants, formes des sorties, cubic spline, rotations et cibles contrôlés. | [asset_inspection.py](../nextgen-contextual-tech/scripts/asset_inspection.py) | [test_animation_monotonic_time_and_output_count](../tests/test_assets_v3.py) |
| 18 | **Comparaison des chaînes LOD** — Réduction géométrique, matériaux, pivots et enveloppes sur une liste explicitement ordonnée. | [lod_tools.py](../nextgen-contextual-tech/scripts/lod_tools.py) | [test_explicit_lod_chain_identity_and_monotonicity](../tests/test_assets_v3.py) |
| 19 | **LOD selon la projection** — FOV horizontal/vertical, résolution, render scale, importance, hystérésis et orthographique. | [lod_tools.py](../nextgen-contextual-tech/scripts/lod_tools.py) | [test_orthographic_zoom_and_render_scale](../tests/test_assets_v3.py) |
| 20 | **Budgets d’assets** — Seuils globaux et par catégorie ; fichiers inconnus ou incomplets empêchent un passage complet. | [asset_budgets.py](../nextgen-contextual-tech/scripts/asset_budgets.py) | [test_unknown_files_missing_categories_and_truncation_never_full_pass](../tests/test_assets_v3.py) |

## Mesures et contrôleurs runtime

| Nº | Amélioration et résultat | Code | Test représentatif |
| --- | --- | --- | --- |
| 21 | **Mesure des saccades** — Nombre, ratio, temps excédentaire et rafales au-delà d’un budget explicite. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_explicit_budget_counts_ratio_bursts_and_exact_boundary](../tests/test_runtime_v3_diagnostics.py) |
| 22 | **Variabilité entre essais** — Dispersion et coefficient de variation des statistiques de chaque run, sans mélanger les frames. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_unbalanced_frame_counts_do_not_pool_and_warning_is_configurable](../tests/test_runtime_v3_diagnostics.py) |
| 23 | **Comparaisons appariées** — Paires explicites, uniques et exhaustives, configurations et seeds contrôlés. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_explicit_pairs_ignore_list_order_and_use_paired_effects](../tests/test_runtime_v3_diagnostics.py) |
| 24 | **Chronologie et échauffement temporel** — Horloge, pauses déclarées, warmup et trous de couverture sans supprimer un stall. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_warmup_and_pause_do_not_clip_boundary_crossing_stall](../tests/test_runtime_v3_diagnostics.py) |
| 25 | **Tendance mémoire longue durée** — Pente, durée réellement observée et couverture ; aucune fuite affirmée par simple tendance. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_known_slope_duration_coverage_and_no_leak_claim](../tests/test_runtime_v3_diagnostics.py) |
| 26 | **Annotation des valeurs atypiques** — Bornes interquartiles explicites et échantillons conservés. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_iqr_zero_strict_fence_and_all_samples_retained](../tests/test_runtime_v3_diagnostics.py) |
| 27 | **Latence entrée-présentation** — Appariement par identifiant et horloge monotone, distinct du frame time. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_id_matching_not_positional_and_distinct_from_frame_time](../tests/test_runtime_v3_diagnostics.py) |
| 28 | **Diagnostic réseau** — RTT, variation entre RTT et pertes avec timeout, dénominateur et couverture explicites. | [runtime_diagnostics.py](../nextgen-contextual-tech/scripts/runtime_diagnostics.py) | [test_missing_data_pending_or_sequence_gaps_are_insufficient_not_loss](../tests/test_runtime_v3_diagnostics.py) |
| 29 | **Reprise de la qualité adaptative** — Snapshot/restore versionné avec préférences, réglages, fenêtre, dette et cooldown. | [adaptive-quality.mjs](../nextgen-contextual-tech/assets/runtime/adaptive-quality.mjs) | [full state round trip preserves settings, preferences, debt and cooldown](../tests/test_adaptive_quality_v3.mjs) |
| 30 | **Prévision de simulation distante** — Budget de steps et backlog calculés sans exécuter le reducer ni modifier les populations. | [zone-simulation.mjs](../nextgen-contextual-tech/assets/runtime/zone-simulation.mjs) | [over-budget forecast preserves transfers, clock and population without invoking reducer](../tests/test_zone_simulation_v3.mjs) |

## Outils de rapport et de coordination

| Nº | Amélioration et résultat | Code | Test représentatif |
| --- | --- | --- | --- |
| 31 | **CLI unifiée** — Commandes nommées et arguments transmis sans interprétation shell. | [nextgen.py](../nextgen-contextual-tech/scripts/nextgen.py) | [test_dispatch_is_fixed_and_preserves_arguments](../tests/test_toolkit_v3.py) |
| 32 | **Diagnostic d’environnement** — Disponibilité Python/outils/entrées clients, sans invention de support GPU. | [doctor.py](../nextgen-contextual-tech/scripts/doctor.py) | [test_doctor_does_not_infer_runtime](../tests/test_toolkit_v3.py) |
| 33 | **Masquage pour le partage** — Racines absolues, extraits et champs sensibles courants retirés ; revue humaine requise. | [export_report.py](../nextgen-contextual-tech/scripts/export_report.py) | [test_redaction_uses_nested_roots_and_common_auth_fields](../tests/test_toolkit_v3.py) |
| 34 | **Rapports autonomes** — HTML sans ressources externes et Markdown échappé, sans écrasement de fichier. | [export_report.py](../nextgen-contextual-tech/scripts/export_report.py) | [test_html_and_markdown_are_inert](../tests/test_toolkit_v3.py) |
| 35 | **Export SARIF** — Indices statiques informatifs et chemins relatifs ; rapports compacts ou sans candidats refusés. | [export_report.py](../nextgen-contextual-tech/scripts/export_report.py) | [test_sarif_rejects_compact_or_unrelated_reports](../tests/test_toolkit_v3.py) |
| 36 | **Acceptation à cinq catégories** — Performance, assets, visuel, scénarios et revue humaine sur une même révision. | [acceptance.py](../nextgen-contextual-tech/scripts/acceptance.py) | [test_acceptance_requires_five_independent_categories](../tests/test_toolkit_v3.py) |
| 37 | **Manifestes de preuves** — Fichiers choisis, tailles et empreintes ; altération détectée sans exécuter les commandes enregistrées. | [evidence_bundle.py](../nextgen-contextual-tech/scripts/evidence_bundle.py) | [test_evidence_tamper_private_files_and_no_execution](../tests/test_toolkit_v3.py) |
| 38 | **Orchestration des audits** — Étapes connues en lecture seule et sortie extérieure au projet pour éviter l’auto-contamination. | [run_workflow.py](../nextgen-contextual-tech/scripts/run_workflow.py) | [test_workflow_ignores_project_scripts_and_preserves_output](../tests/test_toolkit_v3.py) |
| 39 | **Revue de fraîcheur des sources** — Date choisie, métadonnées manquantes/périmées/futures distinguées ; aucune compatibilité inventée. | [registry_health.py](../nextgen-contextual-tech/scripts/registry_health.py) | [test_registry_freshness_is_metadata_not_support](../tests/test_toolkit_v3.py) |
| 40 | **Coordination des skills** — Rôles, ordre de revue, absences et copies divergentes signalés sans installation. | [coordinate_skills.py](../nextgen-contextual-tech/scripts/coordinate_skills.py) | [test_coordination_surfaces_conflicting_client_copies](../tests/test_toolkit_v3.py) |

## Distribution, traçabilité et publication

| Nº | Amélioration et résultat | Code | Test représentatif |
| --- | --- | --- | --- |
| 41 | **ZIP reproductible** — Contenu autorisé trié, dates et permissions fixes, manifeste complet. | [package_skill.py](../nextgen-contextual-tech/scripts/package_skill.py) | [test_package_is_reproducible_without_cache_files](../tests/test_toolkit_v3.py) |
| 42 | **Vérification d’archive** — Contrôle sans extraction : chemins, doublons, tailles, version, révision et intégrité. | [package_skill.py](../nextgen-contextual-tech/scripts/package_skill.py) | [test_package_rejects_traversal_and_tamper](../tests/test_toolkit_v3.py) |
| 43 | **Révision verrouillée par session** — Même commit et même inventaire pour toute une tâche, y compris hors ligne. | [resolve.py](../bridge/resolve.py) | [test_session_keeps_exact_revision_offline_and_online](../tests/test_bridge_v3.py) |
| 44 | **Concurrence du cache** — Verrou de processus coopérants, attente bornée et historique publié atomiquement. | [resolve.py](../bridge/resolve.py) | [test_contention_and_lock_cleanup](../tests/test_bridge_v3.py) |
| 45 | **Purge contrôlée** — Prévisualisation, protection current/previous/sessions déclarées et préservation des fichiers personnels. | [resolve.py](../bridge/resolve.py) | [test_prune_preserves_unmanaged_sidecar_files](../tests/test_bridge_v3.py) |
| 46 | **Installation transactionnelle des deux clients** — Rollback de ses nouvelles écritures si le second client échoue, modifications concurrentes préservées. | [install.py](../bridge/install.py) | [test_two_client_install_rolls_back_second_write_failure](../tests/test_bridge_v3.py) |
| 47 | **Validation des ressources et métadonnées UI** — Liens locaux, chemins et frontmatter contrôlés ; interface OpenAI facultative incluse. | [validate_skill.py](../nextgen-contextual-tech/scripts/validate_skill.py) | [test_skill_validator_rejects_escaping_link_and_duplicate_key](../tests/test_toolkit_v3.py) |
| 48 | **Traçabilité des 50 améliorations** — Identifiants ordonnés et correspondance code/tests nommés vérifiés. | [validate_improvements.py](../nextgen-contextual-tech/scripts/validate_improvements.py) | [test_traceability_rejects_missing_case_and_duplicate_id](../tests/test_toolkit_v3.py) |
| 49 | **Contrôle de publication reproductible** — Structure, registre, code, paquet et suites Python/Node ; absence d’exécution signalée. | [release_check.py](../nextgen-contextual-tech/scripts/release_check.py) | [test_release_does_not_claim_unrun_tests](../tests/test_toolkit_v3.py) |
| 50 | **Bilan de distribution vérifiable** — Pagination, unicité, fusion et checks des HEAD enregistrés ; jamais une autorisation de fusion. | [rollout_report.py](../nextgen-contextual-tech/scripts/rollout_report.py) | [test_rollout_snapshot_never_authorizes_merge](../tests/test_toolkit_v3.py) |

## Exécution et portée

```bash
python -B nextgen-contextual-tech/scripts/validate_improvements.py .
python -B nextgen-contextual-tech/scripts/release_check.py . --tests
```

- Le contrôle structurel seul retourne `incomplete` ; les tests ne sont pas déclarés exécutés implicitement.
- Les ressources compressées/sparse non décodables et les métriques absentes restent inconnues.
- L’acceptation exige cinq catégories et une revue humaine déclarée ; le logiciel n’authentifie pas les captures ni le reviewer.
- Les wrappers déjà installés dans les consommateurs ne sont pas réécrits automatiquement. Le skill central peut évoluer via leur sélection de CI validée ; les nouveaux flags du bridge nécessitent un helper à jour.
- L’inventaire public de déploiement est un instantané : [139 PR, dont 132 fusionnées et 7 ouvertes](deployment/central-bridge-inventory-2027-01-02.md). Aucune de ces sept PR n’est fusionnée par ce lot.

## Guides

- [Workflow principal](../nextgen-contextual-tech/SKILL.md)
- [Contexte et décisions](../nextgen-contextual-tech/references/context-routing.md)
- [Assets](../nextgen-contextual-tech/references/asset-tools.md)
- [Diagnostics runtime](../nextgen-contextual-tech/references/runtime-diagnostics.md)
- [Outils de preuve et distribution](../nextgen-contextual-tech/references/toolkit.md)
- [Installation et récupération](../nextgen-contextual-tech/references/deployment.md)

## Régression de pertinence vérifiée

Une évaluation indépendante a montré que les profils web/mobile proposaient trop de techniques GPU/3D à un jeu Canvas 2D à rendu fixe. Le routage reconnaît désormais « 2D browser fighting game » et conserve les contraintes explicites du renderer, des sprites et du mode local. Les exclusions automatiques gardent leurs lignes de preuve et ne deviennent jamais des déclarations matérielles. Un projet mixte, une analyse incomplète ou une décision explicite différente déclenchent une revue ou lèvent ces exclusions. Les huit régressions supplémentaires figurent dans `CanvasScopeTests`.
