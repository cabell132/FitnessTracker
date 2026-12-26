# CHANGELOG

<!-- markdownlint-disable MD024 -->

<!-- version list -->

## v1.8.0 (2026-12-26)

### Bug Fixes

- Keep Stop checks on the checkout the agent is in
  ([`735ece1`](https://github.com/cabell132/FitnessTracker/commit/735ece133f0b00e2c32783f26515d4f2ffeb20e5))

- Run Claude hook scripts from the project root
  ([`3824faa`](https://github.com/cabell132/FitnessTracker/commit/3824faaad7f803568a23c22a7ef26eb6348348f0))

- **database**: Remove duplicate columns from the Hevy set model
  ([`f4ebaf6`](https://github.com/cabell132/FitnessTracker/commit/f4ebaf66c7536f77c2847259c38c0c10cb2cf907))

- **hevy**: Accept workouts without volume_doubling_enabled
  ([`55d9897`](https://github.com/cabell132/FitnessTracker/commit/55d9897bb6430240acbb11c6c95851a6db940ff9))

- **sync**: Align webhook schema and add private token setup
  ([`1318d90`](https://github.com/cabell132/FitnessTracker/commit/1318d900dd50106319299d0dd29cd4142c044eba))

- **sync**: Keep old charts when an item on a shared target has no chart
  ([`28ac76b`](https://github.com/cabell132/FitnessTracker/commit/28ac76b588a1d35c6749fad1838078c90079a5c7))

- **sync**: Remove old charts when the new chart only lacks heart rate
  ([`e294164`](https://github.com/cabell132/FitnessTracker/commit/e294164cddd4f7e0ca06f2c8c6f9e2c8a03115f0))

- **sync**: Run webhook agent with Claude Code and let it record decisions
  ([`3a6f28f`](https://github.com/cabell132/FitnessTracker/commit/3a6f28f29871c1fb28546acd951800e3ee009441))

- **sync**: Start webhook worker after reboot
  ([`6184430`](https://github.com/cabell132/FitnessTracker/commit/6184430305447520c4bc0f1e6a4ffd353b14c53d))

### Features

- **sync**: Queue Hevy workout webhooks for agent sync
  ([`2004c37`](https://github.com/cabell132/FitnessTracker/commit/2004c37246d4c7daaa14897030b75fbdd715fff6))

### Refactoring

- **sync**: Checkpoint reviewed workflow and cardio changes
  ([`344bee6`](https://github.com/cabell132/FitnessTracker/commit/344bee67ce0c4f5663518901b364594e0c7b2c53))


## v1.7.0 (2026-09-26)

### Chores

- Remove semgrep sloppylint and pip-audit pre-commit hooks
  ([`c478a43`](https://github.com/cabell132/FitnessTracker/commit/c478a4386d53df8b2ca5f5e5d0fe99f9831703f1))

### Documentation

- Rename agent guidance and add simplicity principles
  ([`7a63aca`](https://github.com/cabell132/FitnessTracker/commit/7a63aca343d0ce6f4b019c33ddb8f5294eddba38))

### Features

- **sync**: Reconcile VeSync weights with TrueCoach
  ([`592233a`](https://github.com/cabell132/FitnessTracker/commit/592233a9b3771a059283594db8c3a6b25a14608a))

## v1.6.0 (2026-09-05)

### Features

- **hevy**: Persist web workout metadata in database schema
  ([`833f84a`](https://github.com/cabell132/FitnessTracker/commit/833f84ad7d1474924eabb4ddf3d515535ec14324))

## v1.5.0 (2026-09-05)

### Features

- Refresh Hevy web authentication
  ([`7b4081f`](https://github.com/cabell132/FitnessTracker/commit/7b4081fdbc93e3f0c452af25841359a32e2c3693))

- **hevy**: Add website API client and rich workout timestamps
  ([`944bde8`](https://github.com/cabell132/FitnessTracker/commit/944bde8c8774a94b6f81f5baf19dc44757f1f313))

## v1.4.0 (2026-05-23)

### Bug Fixes

- Add routine creation source markers
  ([`121542a`](https://github.com/cabell132/FitnessTracker/commit/121542aa0662536902a2049788480e43b00535cb))

- Prefer routine source marker for hevy workout links
  ([`0a96c06`](https://github.com/cabell132/FitnessTracker/commit/0a96c06e816a72764679d73399a05415b492e279))

- Report routine replacement batch results
  ([`e821714`](https://github.com/cabell132/FitnessTracker/commit/e8217143d32d5cb5defb8f6219d9a37176eae557))

- Retire legacy routine creation path
  ([`2383e16`](https://github.com/cabell132/FitnessTracker/commit/2383e16a9a2b6fc21f7652f8c1ed9ddd43da7365))

### Features

- Add routine replacement batch review gate
  ([`cf3211c`](https://github.com/cabell132/FitnessTracker/commit/cf3211ccdb9e67919f80ad8b9b05fea9b3b3ab29))

- Add strict-safe routine replacement apply
  ([`0169087`](https://github.com/cabell132/FitnessTracker/commit/016908719a6e9c95775975b30f3edf7e8d7c7697))

- Classify routine creation safety
  ([`5d5f91d`](https://github.com/cabell132/FitnessTracker/commit/5d5f91dbc2dab1a372a5456f76d2f1c2700d09c5))

### Refactoring

- Clarify Hevy True Coach id parsing
  ([`0b0d55f`](https://github.com/cabell132/FitnessTracker/commit/0b0d55fc6fc0e612ab914a7839a0e996c8377949))

- Clarify retired routine workflow wiring
  ([`b260cdd`](https://github.com/cabell132/FitnessTracker/commit/b260cdd19000464ec24b9b8b6869acb3c8057433))

- Clarify routine replacement apply helpers
  ([`046da1c`](https://github.com/cabell132/FitnessTracker/commit/046da1cec1db3d3c2c59d0338cb74715c96bc725))

- Clarify routine replacement batch workflow
  ([`bc65044`](https://github.com/cabell132/FitnessTracker/commit/bc65044edddffe85c44ef78e57acc8f9f9fa8cab))

- Clarify routine replacement run summary
  ([`d89f13f`](https://github.com/cabell132/FitnessTracker/commit/d89f13fa8cdb62113f52bb5519dd1c6924d1149c))

- Clarify routine safety reason collection
  ([`c1e1fd6`](https://github.com/cabell132/FitnessTracker/commit/c1e1fd6cca83e709d55d5b1b780c542c5ba2f9ea))

- Clarify routine source markers
  ([`66d5487`](https://github.com/cabell132/FitnessTracker/commit/66d548740790efb87f2637197a3b426311ec71fa))

## v1.3.0 (2026-05-21)

## v1.2.0 (2026-05-19)

### Bug Fixes

- Allow notes-only generated circuit exercises
  ([`f385fd3`](https://github.com/cabell132/FitnessTracker/commit/f385fd3a896d60e04f85c7df7144f9f7eec32565))

- Enforce inline backfill omissions
  ([`95eb343`](https://github.com/cabell132/FitnessTracker/commit/95eb3436685ba475a01a51d37146a67b0f021420))

- Require backfill replacement decisions
  ([`9a3904c`](https://github.com/cabell132/FitnessTracker/commit/9a3904cfe73835b0f8954e617e52651483c295d2))

- Route backfill circuits through split core
  ([`2889c49`](https://github.com/cabell132/FitnessTracker/commit/2889c495b93b6e94d9039380915accc91020a740))

### Chores

- Add sandcastle make target
  ([`7d8ebb4`](https://github.com/cabell132/FitnessTracker/commit/7d8ebb4b4759333dfe81a48986c28604d6746dbd))

### Documentation

- Define split circuit planning
  ([`76d0ef4`](https://github.com/cabell132/FitnessTracker/commit/76d0ef41918dc189f19360c209879342abd94add))

### Features

- Add split circuit planning core
  ([`51c1422`](https://github.com/cabell132/FitnessTracker/commit/51c142271a75eb6f58908e3cc205cf837ff68d0a))

### Refactoring

- Clarify backfill omission parsing
  ([`571542d`](https://github.com/cabell132/FitnessTracker/commit/571542d61196c6beaec5ed9b77f816be95fd9657))

- Clarify backfill replacement handling
  ([`a8818dc`](https://github.com/cabell132/FitnessTracker/commit/a8818dc73264e24bb55e08e36be6c1ad63330a4b))

- Clarify notes-only circuit blocker logic
  ([`075957a`](https://github.com/cabell132/FitnessTracker/commit/075957ae56c43d16383b18eabdb43783eeebc39b))

- Clarify split circuit note context
  ([`cfb6626`](https://github.com/cabell132/FitnessTracker/commit/cfb6626963c6f05072c4a156292635a57dc93f30))

- Clarify split circuit review bridge
  ([`b955422`](https://github.com/cabell132/FitnessTracker/commit/b95542279b0f67da8fdd8984a1d286c5ca4592da))

- Clarify split circuit set rows
  ([`46b4281`](https://github.com/cabell132/FitnessTracker/commit/46b428172b3616893beb30434c7c18ce737febe7))

- Consolidate split circuit notes
  ([`4394f84`](https://github.com/cabell132/FitnessTracker/commit/4394f84eb0fa0c7841f0e86383d8202791691187))

## v1.1.0 (2026-05-19)

## v1.0.0 (2026-05-19)

- Initial Release
