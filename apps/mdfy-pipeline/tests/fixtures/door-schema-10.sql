BEGIN TRANSACTION;
CREATE TABLE attempts (
                        unit TEXT PRIMARY KEY,
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        epoch INTEGER NOT NULL,
                        step TEXT NOT NULL,
                        released INTEGER NOT NULL DEFAULT 0
                    );
INSERT INTO "attempts" VALUES('described.txt-convert','01a2be1c-45d8-75d8-8f13-1e5bc70ca587',0,'convert',0);
INSERT INTO "attempts" VALUES('described.txt-describe','01a2be1c-45d8-75d8-8f13-1e5bc70ca587',0,'describe',0);
INSERT INTO "attempts" VALUES('capped.docx-convert','01a2be1c-45db-7323-8c46-be628651a79f',0,'convert',0);
INSERT INTO "attempts" VALUES('capped.docx-describe','01a2be1c-45db-7323-8c46-be628651a79f',0,'describe',0);
INSERT INTO "attempts" VALUES('recording.m4a-convert','01a2be1c-45de-73ab-bf2c-717e3ea20102',0,'convert',0);
INSERT INTO "attempts" VALUES('recording.m4a-describe','01a2be1c-45de-73ab-bf2c-717e3ea20102',0,'describe',0);
INSERT INTO "attempts" VALUES('waits-for-its-description.pdf-convert','01a2be1c-45e1-7525-a48a-69a401204cec',0,'convert',0);
INSERT INTO "attempts" VALUES('failed-again.docx-convert','01a2be1c-45e2-73cb-b907-1fcbb63384c3',0,'convert',0);
INSERT INTO "attempts" VALUES('failed-again.docx-describe','01a2be1c-45e2-73cb-b907-1fcbb63384c3',0,'describe',0);
INSERT INTO "attempts" VALUES('failed-again','01a2be1c-45e2-73cb-b907-1fcbb63384c3',42,'convert',0);
INSERT INTO "attempts" VALUES('pressed.docx-convert','01a2be1c-45e7-728c-8a54-b01f8f2616e6',0,'convert',0);
INSERT INTO "attempts" VALUES('pressed.docx-describe','01a2be1c-45e7-728c-8a54-b01f8f2616e6',0,'describe',0);
CREATE TABLE events (
                        seq INTEGER PRIMARY KEY,
                        at TEXT NOT NULL,
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        change TEXT NOT NULL,
                        fields TEXT NOT NULL
                    );
INSERT INTO "events" VALUES(1,'2026-12-28T19:24:13.656108+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','received','{}');
INSERT INTO "events" VALUES(2,'2026-12-28T19:24:13.657161+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','step_started','{"epoch": 0, "unit": "described.txt-convert", "step": "convert"}');
INSERT INTO "events" VALUES(3,'2026-12-28T19:24:13.657513+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(4,'2026-12-28T19:24:13.657513+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','note_written','{"epoch": 0, "note_sha256": "bfe2cf04156146df598a608773271f727454ad049014ce3b7bc9dd55da807965"}');
INSERT INTO "events" VALUES(5,'2026-12-28T19:24:13.657513+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','step_finished','{"epoch": 0, "unit": "described.txt-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(6,'2026-12-28T19:24:13.658040+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','step_started','{"epoch": 0, "unit": "described.txt-describe", "step": "describe"}');
INSERT INTO "events" VALUES(7,'2026-12-28T19:24:13.658573+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','described','{"epoch": 0, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(8,'2026-12-28T19:24:13.658573+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','note_written','{"epoch": 0, "note_sha256": "084b0122a600e751b5cdfef2c2e381cd871ae3ab456c10c76decce20926d2ed3", "step": "describe"}');
INSERT INTO "events" VALUES(9,'2026-12-28T19:24:13.658573+00:00','01a2be1c-45d8-75d8-8f13-1e5bc70ca587','step_finished','{"epoch": 0, "unit": "described.txt-describe", "outcome": "done", "ms": 5, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(10,'2026-12-28T19:24:13.659184+00:00','01a2be1c-45db-7323-8c46-be628651a79f','received','{}');
INSERT INTO "events" VALUES(11,'2026-12-28T19:24:13.659972+00:00','01a2be1c-45db-7323-8c46-be628651a79f','step_started','{"epoch": 0, "unit": "capped.docx-convert", "step": "convert"}');
INSERT INTO "events" VALUES(12,'2026-12-28T19:24:13.660408+00:00','01a2be1c-45db-7323-8c46-be628651a79f','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(13,'2026-12-28T19:24:13.660408+00:00','01a2be1c-45db-7323-8c46-be628651a79f','note_written','{"epoch": 0, "note_sha256": "0a158e7a4625598684bde035c3bb8071cde6da04bed56354aa4e1ce6eca88869"}');
INSERT INTO "events" VALUES(14,'2026-12-28T19:24:13.660408+00:00','01a2be1c-45db-7323-8c46-be628651a79f','step_finished','{"epoch": 0, "unit": "capped.docx-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(15,'2026-12-28T19:24:13.661250+00:00','01a2be1c-45db-7323-8c46-be628651a79f','step_started','{"epoch": 0, "unit": "capped.docx-describe", "step": "describe"}');
INSERT INTO "events" VALUES(16,'2026-12-28T19:24:13.661831+00:00','01a2be1c-45db-7323-8c46-be628651a79f','described','{"epoch": 0, "step": "describe", "reason": "described_capped"}');
INSERT INTO "events" VALUES(17,'2026-12-28T19:24:13.661831+00:00','01a2be1c-45db-7323-8c46-be628651a79f','note_written','{"epoch": 0, "note_sha256": "e5502c2295e8f8664ffbcd86bacc070da5d61f24994206cdc17667de494add5c", "step": "describe"}');
INSERT INTO "events" VALUES(18,'2026-12-28T19:24:13.661831+00:00','01a2be1c-45db-7323-8c46-be628651a79f','step_finished','{"epoch": 0, "unit": "capped.docx-describe", "outcome": "done", "ms": 5, "step": "describe", "reason": "described_capped"}');
INSERT INTO "events" VALUES(19,'2026-12-28T19:24:13.662413+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','received','{}');
INSERT INTO "events" VALUES(20,'2026-12-28T19:24:13.663185+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','step_started','{"epoch": 0, "unit": "recording.m4a-convert", "step": "convert"}');
INSERT INTO "events" VALUES(21,'2026-12-28T19:24:13.663655+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(22,'2026-12-28T19:24:13.663655+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','note_written','{"epoch": 0, "note_sha256": "98d36e162005f26141c37685f75f68eb44d7d17293824bb877d0212a5d012e63"}');
INSERT INTO "events" VALUES(23,'2026-12-28T19:24:13.663655+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','step_finished','{"epoch": 0, "unit": "recording.m4a-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(24,'2026-12-28T19:24:13.664295+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','step_started','{"epoch": 0, "unit": "recording.m4a-describe", "step": "describe"}');
INSERT INTO "events" VALUES(25,'2026-12-28T19:24:13.664839+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','described','{"epoch": 0, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(26,'2026-12-28T19:24:13.664839+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','note_written','{"epoch": 0, "note_sha256": "e78111c281aff2215408efe0757f1fb8577bc4569939e1d5b61f2ff1a1017ef0", "step": "describe"}');
INSERT INTO "events" VALUES(27,'2026-12-28T19:24:13.664839+00:00','01a2be1c-45de-73ab-bf2c-717e3ea20102','step_finished','{"epoch": 0, "unit": "recording.m4a-describe", "outcome": "done", "ms": 5, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(28,'2026-12-28T19:24:13.665430+00:00','01a2be1c-45e1-7525-a48a-69a401204cec','received','{}');
INSERT INTO "events" VALUES(29,'2026-12-28T19:24:13.666016+00:00','01a2be1c-45e1-7525-a48a-69a401204cec','step_started','{"epoch": 0, "unit": "waits-for-its-description.pdf-convert", "step": "convert"}');
INSERT INTO "events" VALUES(30,'2026-12-28T19:24:13.666378+00:00','01a2be1c-45e1-7525-a48a-69a401204cec','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(31,'2026-12-28T19:24:13.666378+00:00','01a2be1c-45e1-7525-a48a-69a401204cec','note_written','{"epoch": 0, "note_sha256": "1bfe93e9d5c5f29de71759d027ade140371d3c70112716d557c22a4501ffbe03"}');
INSERT INTO "events" VALUES(32,'2026-12-28T19:24:13.666378+00:00','01a2be1c-45e1-7525-a48a-69a401204cec','step_finished','{"epoch": 0, "unit": "waits-for-its-description.pdf-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(33,'2026-12-28T19:24:13.666839+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','received','{}');
INSERT INTO "events" VALUES(34,'2026-12-28T19:24:13.667571+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_started','{"epoch": 0, "unit": "failed-again.docx-convert", "step": "convert"}');
INSERT INTO "events" VALUES(35,'2026-12-28T19:24:13.667980+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(36,'2026-12-28T19:24:13.667980+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','note_written','{"epoch": 0, "note_sha256": "940257240da713d2f4a7009df56696b5c1eb4809588571c3e6d458e9f8487f8c"}');
INSERT INTO "events" VALUES(37,'2026-12-28T19:24:13.667980+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_finished','{"epoch": 0, "unit": "failed-again.docx-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(38,'2026-12-28T19:24:13.668553+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_started','{"epoch": 0, "unit": "failed-again.docx-describe", "step": "describe"}');
INSERT INTO "events" VALUES(39,'2026-12-28T19:24:13.669062+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','described','{"epoch": 0, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(40,'2026-12-28T19:24:13.669062+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','note_written','{"epoch": 0, "note_sha256": "bce24b184004416b4d69036e499158168b6b6cde990ffa0cbde0f0c871d679d0", "step": "describe"}');
INSERT INTO "events" VALUES(41,'2026-12-28T19:24:13.669062+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_finished','{"epoch": 0, "unit": "failed-again.docx-describe", "outcome": "done", "ms": 5, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(42,'2026-12-28T19:24:13.669478+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','restarted','{}');
INSERT INTO "events" VALUES(43,'2026-12-28T19:24:13.670134+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_started','{"epoch": 42, "unit": "failed-again", "step": "convert"}');
INSERT INTO "events" VALUES(44,'2026-12-28T19:24:13.670596+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','failed','{"epoch": 42, "reason": "docling_failed"}');
INSERT INTO "events" VALUES(45,'2026-12-28T19:24:13.670596+00:00','01a2be1c-45e2-73cb-b907-1fcbb63384c3','step_finished','{"epoch": 42, "unit": "failed-again", "outcome": "failed", "ms": 5, "reason": "docling_failed", "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(46,'2026-12-28T19:24:13.671080+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','received','{}');
INSERT INTO "events" VALUES(47,'2026-12-28T19:24:13.671772+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','step_started','{"epoch": 0, "unit": "pressed.docx-convert", "step": "convert"}');
INSERT INTO "events" VALUES(48,'2026-12-28T19:24:13.672172+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','converted','{"epoch": 0}');
INSERT INTO "events" VALUES(49,'2026-12-28T19:24:13.672172+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','note_written','{"epoch": 0, "note_sha256": "4449e6a32fead02312879b7fdf5b091949d7881e1f3f1e0c1deb65e6ad008aae"}');
INSERT INTO "events" VALUES(50,'2026-12-28T19:24:13.672172+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','step_finished','{"epoch": 0, "unit": "pressed.docx-convert", "outcome": "done", "ms": 5, "step": "convert", "route": "docling"}');
INSERT INTO "events" VALUES(51,'2026-12-28T19:24:13.672727+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','step_started','{"epoch": 0, "unit": "pressed.docx-describe", "step": "describe"}');
INSERT INTO "events" VALUES(52,'2026-12-28T19:24:13.673262+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','described','{"epoch": 0, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(53,'2026-12-28T19:24:13.673262+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','note_written','{"epoch": 0, "note_sha256": "c57ab8d9d7d80131e219d8222410b3b5eb3ff10cc5c2532bd73187a590b8b404", "step": "describe"}');
INSERT INTO "events" VALUES(54,'2026-12-28T19:24:13.673262+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','step_finished','{"epoch": 0, "unit": "pressed.docx-describe", "outcome": "done", "ms": 5, "step": "describe", "reason": "described"}');
INSERT INTO "events" VALUES(55,'2026-12-28T19:24:13.673655+00:00','01a2be1c-45e7-728c-8a54-b01f8f2616e6','restarted','{}');
INSERT INTO "events" VALUES(56,'2026-12-28T19:24:13.674056+00:00','01a2be1c-45ea-7787-86fc-78fe91a674ee','received','{}');
CREATE TABLE fragment_metadata (
                content_id TEXT NOT NULL, note_content_id TEXT NOT NULL,
                sha256 TEXT NOT NULL, json TEXT NOT NULL,
                PRIMARY KEY(content_id, note_content_id)
            ) WITHOUT ROWID;
CREATE TABLE item_names (
                item_id TEXT PRIMARY KEY REFERENCES items(item_id), names TEXT NOT NULL
            );
INSERT INTO "item_names" VALUES('01a2be1c-45d8-75d8-8f13-1e5bc70ca587','["described.txt", "другое имя.txt"]');
CREATE TABLE items (
                        item_id TEXT PRIMARY KEY,
                        sha256 TEXT NOT NULL UNIQUE,
                        source TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        receipt INTEGER NOT NULL,
                        epoch INTEGER NOT NULL DEFAULT 0,
                        convert TEXT NOT NULL DEFAULT 'waiting',
                        reason TEXT,
                        stage_at TEXT NOT NULL,
                        note TEXT,
                        convert_pages TEXT,
                        convert_model TEXT,
                        describe TEXT,
                        describe_reason TEXT,
                        describe_at TEXT,
                        describe_model TEXT,
                        provenance TEXT,
                        legacy_description INTEGER NOT NULL DEFAULT 0
                    , previous_note TEXT, previous_epoch INTEGER, note_sha256 TEXT, note_bytes INTEGER, previous_note_sha256 TEXT, convert_jobs_not_run TEXT, publication_seq INTEGER, base_note TEXT);
INSERT INTO "items" VALUES('01a2be1c-45d8-75d8-8f13-1e5bc70ca587','75290b798b3bcb2c9264be308e849c9414fa611707ba5db12868c1144e516612','/invented/described.txt','2026-12-28T19:24:13.656108+00:00','text',1,0,'done',NULL,'2026-12-28T19:24:13.657513+00:00','{"markdown": "---\nkind: text\nmedia_type: text/plain\nsha256: 75290b798b3bcb2c9264be308e849c9414fa611707ba5db12868c1144e516612\nsize_bytes: 50\nconverter: docling-comparison\n---\n\nThe words of described.txt.\n\nDescribed — «слова».\n", "sha256": "084b0122a600e751b5cdfef2c2e381cd871ae3ab456c10c76decce20926d2ed3"}',NULL,NULL,'done','described','2026-12-28T19:24:13.658573+00:00','m-local','{"epoch": 0, "note_sha256": "bfe2cf04156146df598a608773271f727454ad049014ce3b7bc9dd55da807965"}',0,NULL,NULL,'084b0122a600e751b5cdfef2c2e381cd871ae3ab456c10c76decce20926d2ed3',220,NULL,NULL,8,NULL);
INSERT INTO "items" VALUES('01a2be1c-45db-7323-8c46-be628651a79f','db09d68beebe00584c9646669ae6c8e716c9587f861e770e6c2c7fe235e57ca5','/invented/capped.docx','2026-12-28T19:24:13.659184+00:00','docx',10,0,'done',NULL,'2026-12-28T19:24:13.660408+00:00','{"markdown": "---\nkind: docx\nmedia_type: application/pdf\nsha256: db09d68beebe00584c9646669ae6c8e716c9587f861e770e6c2c7fe235e57ca5\nsize_bytes: 48\nconverter: docling-comparison\n---\n\nThe words of capped.docx.\n\nDescribed — «слова».\n", "sha256": "e5502c2295e8f8664ffbcd86bacc070da5d61f24994206cdc17667de494add5c"}',NULL,'m-page','done','described_capped','2026-12-28T19:24:13.661831+00:00','m-local','{"epoch": 0, "note_sha256": "0a158e7a4625598684bde035c3bb8071cde6da04bed56354aa4e1ce6eca88869"}',0,NULL,NULL,'e5502c2295e8f8664ffbcd86bacc070da5d61f24994206cdc17667de494add5c',223,NULL,'[{"job": "read_pages", "reason": "model_timeout", "units": 2}]',17,'{"markdown": "---\nkind: docx\nmedia_type: application/pdf\nsha256: db09d68beebe00584c9646669ae6c8e716c9587f861e770e6c2c7fe235e57ca5\nsize_bytes: 26\nconverter: docling-comparison\n---\n\nThe words of capped.docx.\n", "sha256": "0a158e7a4625598684bde035c3bb8071cde6da04bed56354aa4e1ce6eca88869"}');
INSERT INTO "items" VALUES('01a2be1c-45de-73ab-bf2c-717e3ea20102','9f1a4dc2c64c6bd96340b7869cbe1408d600ad42f79ab0190c094168a7b0149b','/invented/recording.m4a','2026-12-28T19:24:13.662413+00:00','media',19,0,'done',NULL,'2026-12-28T19:24:13.663655+00:00','{"markdown": "---\nkind: media\nmedia_type: application/pdf\nsha256: 9f1a4dc2c64c6bd96340b7869cbe1408d600ad42f79ab0190c094168a7b0149b\nsize_bytes: 50\nconverter: docling-comparison\n---\n\nThe words of recording.m4a.\n\nDescribed — «слова».\n", "sha256": "e78111c281aff2215408efe0757f1fb8577bc4569939e1d5b61f2ff1a1017ef0"}',NULL,NULL,'done','described','2026-12-28T19:24:13.664839+00:00','m-local','{"epoch": 0, "note_sha256": "98d36e162005f26141c37685f75f68eb44d7d17293824bb877d0212a5d012e63"}',0,NULL,NULL,'e78111c281aff2215408efe0757f1fb8577bc4569939e1d5b61f2ff1a1017ef0',226,NULL,NULL,26,NULL);
INSERT INTO "items" VALUES('01a2be1c-45e1-7525-a48a-69a401204cec','9658742356d8bec9533918a0eda17b562ba5fc92e43c4ad07c0e5b078f5f8e0f','/invented/waits-for-its-description.pdf','2026-12-28T19:24:13.665430+00:00','pdf',28,0,'done',NULL,'2026-12-28T19:24:13.666378+00:00','{"markdown": "---\nkind: pdf\nmedia_type: application/pdf\nsha256: 9658742356d8bec9533918a0eda17b562ba5fc92e43c4ad07c0e5b078f5f8e0f\nsize_bytes: 44\nconverter: docling-comparison\n---\n\nThe words of waits-for-its-description.pdf.\n", "sha256": "1bfe93e9d5c5f29de71759d027ade140371d3c70112716d557c22a4501ffbe03"}',NULL,NULL,'waiting',NULL,'2026-12-28T19:24:13.666378+00:00',NULL,'{"epoch": 0, "note_sha256": "1bfe93e9d5c5f29de71759d027ade140371d3c70112716d557c22a4501ffbe03"}',0,NULL,NULL,'1bfe93e9d5c5f29de71759d027ade140371d3c70112716d557c22a4501ffbe03',209,NULL,NULL,31,NULL);
INSERT INTO "items" VALUES('01a2be1c-45e2-73cb-b907-1fcbb63384c3','39a49e70a40be4b07164cf0bfa5ff7f759f4d549737928202b7f6bae3dc881b0','/invented/failed-again.docx','2026-12-28T19:24:13.666839+00:00','docx',33,42,'failed','docling_failed','2026-12-28T19:24:13.670596+00:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,'{"markdown": "---\nkind: docx\nmedia_type: application/pdf\nsha256: 39a49e70a40be4b07164cf0bfa5ff7f759f4d549737928202b7f6bae3dc881b0\nsize_bytes: 54\nconverter: docling-comparison\n---\n\nThe words of failed-again.docx.\n\nDescribed — «слова».\n", "sha256": "bce24b184004416b4d69036e499158168b6b6cde990ffa0cbde0f0c871d679d0", "beside": {"provenance": "{\"epoch\": 0, \"note_sha256\": \"940257240da713d2f4a7009df56696b5c1eb4809588571c3e6d458e9f8487f8c\"}", "convert_pages": null, "convert_model": "m-page", "convert_jobs_not_run": null, "describe": "done", "describe_reason": "described", "describe_at": "2026-12-28T19:24:13.669062+00:00", "describe_model": "m-local", "legacy_description": 0, "base_note": null}}',0,NULL,NULL,'bce24b184004416b4d69036e499158168b6b6cde990ffa0cbde0f0c871d679d0',NULL,NULL,NULL);
INSERT INTO "items" VALUES('01a2be1c-45e7-728c-8a54-b01f8f2616e6','47dd4c0b51f478a73cd6914e1984683663620dd4f543f372e7751e9fa2682186','/invented/pressed.docx','2026-12-28T19:24:13.671080+00:00','docx',46,55,'waiting',NULL,'2026-12-28T19:24:13.673655+00:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,'{"markdown": "---\nkind: docx\nmedia_type: application/pdf\nsha256: 47dd4c0b51f478a73cd6914e1984683663620dd4f543f372e7751e9fa2682186\nsize_bytes: 49\nconverter: docling-comparison\n---\n\nThe words of pressed.docx.\n\nDescribed — «слова».\n", "sha256": "c57ab8d9d7d80131e219d8222410b3b5eb3ff10cc5c2532bd73187a590b8b404", "beside": {"provenance": "{\"epoch\": 0, \"note_sha256\": \"4449e6a32fead02312879b7fdf5b091949d7881e1f3f1e0c1deb65e6ad008aae\"}", "convert_pages": null, "convert_model": "m-page", "convert_jobs_not_run": null, "describe": "done", "describe_reason": "described", "describe_at": "2026-12-28T19:24:13.673262+00:00", "describe_model": "m-local", "legacy_description": 0, "base_note": null}}',0,NULL,NULL,'c57ab8d9d7d80131e219d8222410b3b5eb3ff10cc5c2532bd73187a590b8b404',NULL,NULL,NULL);
INSERT INTO "items" VALUES('01a2be1c-45ea-7787-86fc-78fe91a674ee','11507a0e2f5e69d5dfa40a62a1bd7b6ee57e6bcd85c67c9b8431b36fff21c437','/invented/new.csv','2026-12-28T19:24:13.674056+00:00','csv',56,0,'waiting',NULL,'2026-12-28T19:24:13.674056+00:00',NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL);
CREATE TABLE publication_stream (
                id INTEGER PRIMARY KEY CHECK(id = 1), publisher_id TEXT NOT NULL
            );
INSERT INTO "publication_stream" VALUES(1,'01a2be1c-45d5-755f-83fb-30b356616d7e');
CREATE TABLE speech_checkpoints (
                        item_id TEXT NOT NULL REFERENCES items(item_id),
                        epoch INTEGER NOT NULL, core INTEGER NOT NULL CHECK(core BETWEEN 0 AND 4095),
                        payload TEXT NOT NULL, PRIMARY KEY(item_id,epoch,core)
                    );
CREATE INDEX due_items ON items(convert, receipt);
CREATE INDEX item_events ON events(item_id, seq);
CREATE INDEX item_attempts ON attempts(item_id, epoch, step);
CREATE INDEX attempts_released ON attempts(released);
CREATE INDEX due_convert ON items(receipt, item_id, sha256) WHERE convert = 'waiting';
CREATE INDEX due_describe ON items(receipt, item_id, sha256, convert) WHERE describe = 'waiting';
CREATE INDEX failed_convert ON items(item_id) WHERE convert IN ('failed', 'unsupported');
CREATE INDEX failed_describe ON items(item_id) WHERE describe = 'failed';
COMMIT;
PRAGMA user_version = 10;
