# Changelog

## [0.12.0](https://github.com/stritti/ptz-simulator/compare/v0.11.1...v0.12.0) (2026-12-27)


### Features

* skills added ([a3d9c1e](https://github.com/stritti/ptz-simulator/commit/a3d9c1e1c0abdc6198fb0509c4dd07d5b2582d18))


### Bug Fixes

* **visca:** address replies to the sender, check 0p data and simulate pan/tilt reset ([9527b61](https://github.com/stritti/ptz-simulator/commit/9527b61f3c67b1b21650f6f5bbd94a6af7a67600))
* **visca:** end a pan/tilt reset when onvif, ndi or pelco-d take over pan/tilt ([c4bbb9d](https://github.com/stritti/ptz-simulator/commit/c4bbb9d49199e067360f9102c4218beea7eb19fe))

## [0.11.1](https://github.com/stritti/ptz-simulator/compare/v0.11.0...v0.11.1) (2026-12-12)


### Bug Fixes

* **onvif:** adapt an out-of-range BitrateLimit instead of a fault ([95004b8](https://github.com/stritti/ptz-simulator/commit/95004b8baad21fbb62341e82b3f5d503c0ca1fdb))
* **pelco:** apply fault injection and capture to Pelco-D over the pty ([cbefd9a](https://github.com/stritti/ptz-simulator/commit/cbefd9aebcf76e0beb968550aa871520fd6526b8))

## [0.11.0](https://github.com/stritti/ptz-simulator/compare/v0.10.0...v0.11.0) (2026-12-11)


### Features

* **state:** keep exact preset positions and persist them with --preset-file ([7d8206f](https://github.com/stritti/ptz-simulator/commit/7d8206fe2e84935b222f1e53b90779b60e5f4e8c))
* **state:** validate preset names and preset file path at start-up ([0555f22](https://github.com/stritti/ptz-simulator/commit/0555f22f8e497f708744cc5d65bd286715b005be))

## [0.10.0](https://github.com/stritti/ptz-simulator/compare/v0.9.0...v0.10.0) (2026-11-21)


### Features

* **tui:** quieter chrome, coloured dashboard and a fuller command log ([2e17be7](https://github.com/stritti/ptz-simulator/commit/2e17be7055b2bb91cb26cde12e898c328173a1fd))
* **tui:** support mouse clicks on tabs and shortcut bar ([5987cfe](https://github.com/stritti/ptz-simulator/commit/5987cfe811a10b97552a039b88b9d5c631b1c526))
* **tui:** support mouse clicks on tabs and shortcut bar ([c41fd09](https://github.com/stritti/ptz-simulator/commit/c41fd092ee106d8bf71edf5b66a4e02a5dbcc518))
* **tui:** use , and . for jog speed, usable on German keyboards ([4f2635b](https://github.com/stritti/ptz-simulator/commit/4f2635bd63019900f219c4cfdaef3f3ed3aec39b))
* **tui:** use , and . for jog speed, usable on German keyboards ([69329b8](https://github.com/stritti/ptz-simulator/commit/69329b83145ba7b4a3f4339e31c7f72bd00485c6))


### Documentation

* **tui:** show the new terminal dashboard in screenshots ([7bd4bd1](https://github.com/stritti/ptz-simulator/commit/7bd4bd1d339bea670489227a7121a7b1897fbe31))

## [0.9.0](https://github.com/stritti/ptz-simulator/compare/v0.8.0...v0.9.0) (2026-11-16)


### Features

* **cli:** add fault injection, capture and replay options ([41656d3](https://github.com/stritti/ptz-simulator/commit/41656d36ec5126968244f90a8081e03a4249ca31))
* **onvif:** drive focus via the Imaging service Move/Stop ([98057b5](https://github.com/stritti/ptz-simulator/commit/98057b5ee9d05ee12824afc4e0b8603c70c45f2f))
* **onvif:** port imaging focus Move/Stop onto response() style ([403aa8f](https://github.com/stritti/ptz-simulator/commit/403aa8f73aa9323e3f7c71045ab8874278855798))
* **onvif:** port imaging focus Move/Stop onto the service mixins ([726e710](https://github.com/stritti/ptz-simulator/commit/726e7106c6db8c185099be86bf512049e9b52b5e))


### Bug Fixes

* **cli:** deliver delayed replies on half-close and bound the UDP sender cache ([3a5c0b9](https://github.com/stritti/ptz-simulator/commit/3a5c0b95ec18b2872faf3437d947372943d2a88a))
* **cli:** disconnect after delivered replies and replay ONVIF captures ([3dcb2f2](https://github.com/stritti/ptz-simulator/commit/3dcb2f2559797c31f20233cd9fd1ef03c677a6a6))
* **cli:** per-connection pending waits, link release on close, capture all Sony datagrams ([feba4f7](https://github.com/stritti/ptz-simulator/commit/feba4f7ff70f4e424c6815c2c66c573efcd79df7))
* **cli:** review round 2 for fault injection: replay, pty disconnect, capture timeline ([2a39feb](https://github.com/stritti/ptz-simulator/commit/2a39feb45d75e23b4a4ccdde7d7212fcc525fb77))
* **cli:** treat a connection reset in ptzsim send like EOF ([742b1c2](https://github.com/stritti/ptz-simulator/commit/742b1c243771389c90caa838324dc00e5b94d7c6))
* **onvif:** standby guard and validation order for imaging focus Move ([ad02541](https://github.com/stritti/ptz-simulator/commit/ad0254174fa4c7968834cfc77c7317772230a573))

## [0.8.0](https://github.com/stritti/ptz-simulator/compare/v0.7.0...v0.8.0) (2026-11-09)


### Features

* **skills:** add ndi-ptz-interface skill ([7883975](https://github.com/stritti/ptz-simulator/commit/78839754bc67ca362c1e9292ea2983f55f1b54b7))


### Bug Fixes

* **skills:** address ndi review round ([cae5d12](https://github.com/stritti/ptz-simulator/commit/cae5d128758414d56de8bfb06e99b865f3f4db70))

## [0.7.0](https://github.com/stritti/ptz-simulator/compare/v0.6.0...v0.7.0) (2026-11-08)


### Features

* **cli:** name the port and the fix when a port cannot be bound ([2086e34](https://github.com/stritti/ptz-simulator/commit/2086e34bf4e175354f6bed37ed75e76c338954e9))
* **network:** list LAN IPv4 addresses and hostname first for clients ([95780d4](https://github.com/stritti/ptz-simulator/commit/95780d4cf2929fe56d2b42987ae5e23b0e1daef0))
* **testing:** add client-side assertions and log VISCA/IP control errors ([86c29bd](https://github.com/stritti/ptz-simulator/commit/86c29bd0e463274000871a5d62406351831eb951))
* **tui:** explain the read-only dashboard when curses is missing ([f83f68d](https://github.com/stritti/ptz-simulator/commit/f83f68d67f1e124f876f5134f7a77d680ff93e45))


### Bug Fixes

* **network:** show only the --host address as client address ([4a0b026](https://github.com/stritti/ptz-simulator/commit/4a0b02621830cbd638c92f17af652b541ce9953b))
* **testing:** keep rejected commands apart from the bounded command log ([85bd278](https://github.com/stritti/ptz-simulator/commit/85bd278c77951e39d98883eaadcdc4bf077c7df8))


### Documentation

* document running on windows and testing from another device ([0942fd4](https://github.com/stritti/ptz-simulator/commit/0942fd429f902ffd4e283a661879689d5927f287))
* **skills:** add client-side conformance checklist and install notes ([1d423fa](https://github.com/stritti/ptz-simulator/commit/1d423fae7a6a72dff00cc660d3b521e20a35ef4c))

## [0.6.0](https://github.com/stritti/ptz-simulator/compare/v0.5.0...v0.6.0) (2026-11-07)


### ⚠ BREAKING CHANGES

* **skills:** scripts/install-skills.sh is removed. Install the agent skills with the skills.sh CLI instead: npx skills add stritti/ptz-simulator --skill <name> -a <agent> --yes

### Features

* **pelco-d:** set and query pan/tilt/zoom position ([62d9f89](https://github.com/stritti/ptz-simulator/commit/62d9f89068dae173ec44a3f9d91c9aab5aed9137))
* **pelco-d:** set and query pan/tilt/zoom position ([590e43c](https://github.com/stritti/ptz-simulator/commit/590e43c57695cf7987b869381f2a24d8d08eb736))
* **skills:** distribute skills via skills.sh, drop install-skills.sh ([521b26d](https://github.com/stritti/ptz-simulator/commit/521b26d37082cf4110e52b3f7904bacae7edc9b3))


### Bug Fixes

* align Pelco-D responses and ONVIF PTZ faults with their specs ([e5b7fd2](https://github.com/stritti/ptz-simulator/commit/e5b7fd2ed2db5c2d48210b13fba37e8c906e1e43))
* **onvif:** return the PTZ service faults for spaces, speeds and tokens ([a1c2115](https://github.com/stritti/ptz-simulator/commit/a1c2115ab2a601f07da6fcd6942fa565b6ada2a2))
* **pelco-d:** answer and validate standard commands per the Pelco-D spec ([99c8eef](https://github.com/stritti/ptz-simulator/commit/99c8eef64eb61f885843906365a1692188c20772))
* **pelco-d:** keep a preset recall running when the runaway timer fires ([4977857](https://github.com/stritti/ptz-simulator/commit/49778571a2dfe4a40d30783236917408cd124808))
* **pelco-d:** keep runaway timeout for axes a position command leaves driving ([7022801](https://github.com/stritti/ptz-simulator/commit/702280112f4f7ef194c90e138ede22be84714110))
* **pelco-d:** let the runaway timer stop only motion the Pelco drive started ([415d51a](https://github.com/stritti/ptz-simulator/commit/415d51a3da6911e582c249c051a970f11465d1f6))
* **pelco-d:** set position moves only the addressed axis ([b42443c](https://github.com/stritti/ptz-simulator/commit/b42443c6386b122bce094f636529448c719b459a))


### Documentation

* **skills:** document install via skills.sh CLI and add badge ([0ccb41f](https://github.com/stritti/ptz-simulator/commit/0ccb41fb597ec15d7ff6a4d84f5ccd3a49b713a7))
* **skills:** document install via skills.sh CLI and add badge ([f288064](https://github.com/stritti/ptz-simulator/commit/f28806492e2a126e1a0d6c36e6c3f7c9bd62f4ac))
* **website:** add a specification reference with the ONVIF specs ([ee1f8a3](https://github.com/stritti/ptz-simulator/commit/ee1f8a38335a18bc8ba3a616419c4b53452843a7))
* **website:** resolve README links to pages in docs subdirectories ([de6d8ce](https://github.com/stritti/ptz-simulator/commit/de6d8ce1a676959ae9b134f102ddf1e8a556dc3b))

## [0.5.0](https://github.com/stritti/ptz-simulator/compare/v0.4.0...v0.5.0) (2026-11-07)


### Features

* **skills:** add pelco-d-interface skill ([fb31471](https://github.com/stritti/ptz-simulator/commit/fb31471659890b0da2a070a5554896a6505ff2c8))


### Bug Fixes

* **skills:** address pelco-d review round ([0baedbd](https://github.com/stritti/ptz-simulator/commit/0baedbd51e8112b332cf09362a33dcaddb944ccb))
* **skills:** address pelco-d review round two ([c0effe4](https://github.com/stritti/ptz-simulator/commit/c0effe48b186f3b821dbcedbdd13ae9084d5f57b))


### Documentation

* mention pelco-d in README transports and skills intro ([4ee73de](https://github.com/stritti/ptz-simulator/commit/4ee73de1ef360f3df4e69e9a3834cdc4b24b6278))

## [0.4.0](https://github.com/stritti/ptz-simulator/compare/v0.3.0...v0.4.0) (2026-11-07)


### Features

* **pelco-d:** simulate Pelco-D over a serial pseudo terminal ([3f45b8a](https://github.com/stritti/ptz-simulator/commit/3f45b8a72c377e37aa0b762533b6f2ec81b14a03))
* **skills:** add agent skills for conformant camera interfaces ([857b92e](https://github.com/stritti/ptz-simulator/commit/857b92e08d35ad486090ee87cf96a8d2c3da99ba))


### Bug Fixes

* **pelco-d:** correct preset, focus-near, speed and response encoding ([129ff42](https://github.com/stritti/ptz-simulator/commit/129ff425eaeb5348dd6e5e8fb60844564dbb6e13))
* **pelco-d:** resync splitter after invalid frames, honor --instant on recall ([9ce6a64](https://github.com/stritti/ptz-simulator/commit/9ce6a64ea5faab7d21e6b2bf5a61a4d4a1a65035))
* **skills:** address codex review findings ([f9a0baa](https://github.com/stritti/ptz-simulator/commit/f9a0baab32a241387c801ce1184f63f00d28a777))
* **skills:** address eighth codex review round ([510f650](https://github.com/stritti/ptz-simulator/commit/510f650be7a0c6e5bfdaed739e726868ab250c24))
* **skills:** address eleventh codex review round ([e253f34](https://github.com/stritti/ptz-simulator/commit/e253f3408ff3b688bf8f3bcd6df52917cfe971ee))
* **skills:** address fifth codex review round ([498e5d9](https://github.com/stritti/ptz-simulator/commit/498e5d9694316416b41d6fb40ddd136daabcc672))
* **skills:** address fourteenth codex review round ([52335cd](https://github.com/stritti/ptz-simulator/commit/52335cd9819d74fbfa7d4fa6f143b191dcc594ca))
* **skills:** address fourth codex review round ([58c77da](https://github.com/stritti/ptz-simulator/commit/58c77daa9aa6cb4a1e078448a475d1ed32b6a40f))
* **skills:** address ninth codex review round ([13696b3](https://github.com/stritti/ptz-simulator/commit/13696b34da3cb0ea40d17dc4f73b268167f037b0))
* **skills:** address second codex review round ([491387f](https://github.com/stritti/ptz-simulator/commit/491387f120a1000212a689bf78589b4c56bbd9f9))
* **skills:** address seventh codex review round ([7cba59e](https://github.com/stritti/ptz-simulator/commit/7cba59e62940617459c2c77350e46512c66fa19a))
* **skills:** address sixth codex review round ([bfe1d8f](https://github.com/stritti/ptz-simulator/commit/bfe1d8f7f4966fde8f27322a538d8ed7d928cae9))
* **skills:** address tenth codex review round ([7ebc402](https://github.com/stritti/ptz-simulator/commit/7ebc402bcc9294fcee07d1d33d3d9c29ae836988))
* **skills:** address third codex review round ([8e2dd5b](https://github.com/stritti/ptz-simulator/commit/8e2dd5b07f63447853d01205891402f4fe77ba95))
* **skills:** address thirteenth codex review round ([5f279f7](https://github.com/stritti/ptz-simulator/commit/5f279f76121b8506605fd859ee4bb2dd6c028d98))
* **skills:** address twelfth codex review round ([3259e7d](https://github.com/stritti/ptz-simulator/commit/3259e7deb1d97b57a1617dbca89762a83ba30297))


### Documentation

* list supported standards with versions and references ([58ee9a6](https://github.com/stritti/ptz-simulator/commit/58ee9a61a84e05125cb129b9d4e47544deb2fc97))
* make PyPI badge track new releases within minutes ([c3c3662](https://github.com/stritti/ptz-simulator/commit/c3c3662f00081d8e47d042e550c31abd7dbf87a2))
* state the implemented WS-Discovery version (1.0, 2005/04) ([19f78d4](https://github.com/stritti/ptz-simulator/commit/19f78d4808cca53a1fda1b565b8702da88c784af))
* **website:** add agent skills page to the documentation site ([3cdff2b](https://github.com/stritti/ptz-simulator/commit/3cdff2b7ac1fa14d556cb129f16116052356b4b1))
* **website:** document Pelco-D on the documentation site ([35177c5](https://github.com/stritti/ptz-simulator/commit/35177c50b64159986c0cf1abd3b611ab88e327fb))

## [0.3.0](https://github.com/stritti/ptz-simulator/compare/v0.2.0...v0.3.0) (2026-11-06)


### Features

* add protocol plugin interface for adding new protocols ([d2ecf5a](https://github.com/stritti/ptz-simulator/commit/d2ecf5a83bed20adc0e78dfcca24f00b7c797c62))
* **onvif:** add network health endpoint ([2c18e8d](https://github.com/stritti/ptz-simulator/commit/2c18e8d00bb7553bb4c825c8302ed0894d2423cf))
* **tui:** add landmarks to the simulated camera picture ([82c79e8](https://github.com/stritti/ptz-simulator/commit/82c79e8c2cdb386c717d51d3b7f420c084cc72e3))
* **tui:** add network-aware terminal dashboard ([cb74e86](https://github.com/stritti/ptz-simulator/commit/cb74e86a2bd48ce3566a1214cfedf3ffed0c1cbf))


### Bug Fixes

* **onvif:** protect health details without blocking camera control ([dc93aeb](https://github.com/stritti/ptz-simulator/commit/dc93aeb546f8a409a8b9e0de3ddb55aab0c5e3dd))
* release the serial pty and the NDI source when the simulator stops ([bb2e29e](https://github.com/stritti/ptz-simulator/commit/bb2e29e5e254ae68843704c83d48929ab965ffc8))
* stop a protocol plugin that fails during start-up ([2689a6e](https://github.com/stritti/ptz-simulator/commit/2689a6efbf653f0fae2b0e8d390fd782e7170095))
* **visca:** let a newer move supersede an older socket, keep cancel retransmit protected ([9f141a4](https://github.com/stritti/ptz-simulator/commit/9f141a479b22e96e48925cd278417c2af7141bfe))
* **visca:** two command sockets, IF_Clear, address set and 100 presets ([e350a2e](https://github.com/stritti/ptz-simulator/commit/e350a2e8f5544b79e64e668c34006096871131db))
* **visca:** two command sockets, IF_Clear, address set and 100 presets per Sony list ([e8fe66e](https://github.com/stritti/ptz-simulator/commit/e8fe66e78f5dc97cd82f621f40e07fbd79f436fd))


### Documentation

* add camera scene page with landmark images and coordinates ([a919846](https://github.com/stritti/ptz-simulator/commit/a91984624d7aa3d1c1b33cffb6de3a6d15158ab2))
* add status badges to README and website ([e6670b6](https://github.com/stritti/ptz-simulator/commit/e6670b66548ae6088fdac9ea2acc263ced52bdf8))
* link the protocol guide from README and AGENTS.md ([a050ece](https://github.com/stritti/ptz-simulator/commit/a050ece6f3ae426dbeb8cb8eceda7c6e487fddd2))
* **site:** add copyright and MIT license notice to footer ([fab9de1](https://github.com/stritti/ptz-simulator/commit/fab9de1e3764cdcec39be2609f7d27f1e82cc438))
* **website:** unify documentation under docs ([869e44a](https://github.com/stritti/ptz-simulator/commit/869e44ab6f0b1070e1380686cf19dc2e90dc38e8))

## [0.2.0](https://github.com/stritti/ptz-simulator/compare/v0.1.0...v0.2.0) (2026-11-06)


### Features

* interactive TUI with keyboard control ([a97b69f](https://github.com/stritti/ptz-simulator/commit/a97b69f9310e32a034460b6d015f4639c7fadc2c))
* **onvif:** --onvif-no-absolute simulates a camera without AbsoluteMove ([351890e](https://github.com/stritti/ptz-simulator/commit/351890e3b50a480591ed76a000f94bd9452420e9))
* **onvif:** Profile S basics and spec fixes (imaging dispatch, digest 401) ([56f57bf](https://github.com/stritti/ptz-simulator/commit/56f57bf8a1bd4f40250a2c046448301d9fc0f2b4))
* **onvif:** Profile S basics for media profile and device management ([e50918d](https://github.com/stritti/ptz-simulator/commit/e50918d43f65569a1c7ba68e0fc6f589afe06a50))
* PTZ camera simulator (ONVIF, VISCA, NDI) ([02fe1ff](https://github.com/stritti/ptz-simulator/commit/02fe1ffc07165d700701bea37858273fb9323421))
* **tui:** show the camera picture at the current position ([bd9ca2e](https://github.com/stritti/ptz-simulator/commit/bd9ca2e1287fcb6cbc6929c28bd221763b80ae7f))


### Bug Fixes

* **onvif:** enforce PTZ configuration removal and escape discovery scopes ([2c3dbc4](https://github.com/stritti/ptz-simulator/commit/2c3dbc4230a8af1a2787aea3ba8cc224be3c3fb7))
* **onvif:** follow ONVIF Core/PTZ spec 26.06 ([0fd4e52](https://github.com/stritti/ptz-simulator/commit/0fd4e522c0e261669b62d197a9ead5906862eea2))
* **onvif:** imaging dispatch, digest 401 and GetWsdlUrl per Core/Imaging spec ([169e915](https://github.com/stritti/ptz-simulator/commit/169e9159255db78354e97c89d1cc4f57644c1377))
* **visca,ndi:** follow the Sony VISCA-over-IP reference and the NDI SDK ([5985a96](https://github.com/stritti/ptz-simulator/commit/5985a96137b3fb0b036ee0e64af57eef04ec1b1c))


### Documentation

* add TUI screenshot to homepage ([76b9b34](https://github.com/stritti/ptz-simulator/commit/76b9b34c3e66061d814e6f56d5870dfe99eca9e1))
* add VitePress GitHub Pages site ([9b87461](https://github.com/stritti/ptz-simulator/commit/9b87461363b71779042e309f3a9830027a7e9c51))
* clarify hidden changelog types in AGENTS.md ([41795d4](https://github.com/stritti/ptz-simulator/commit/41795d444653ea8e64dd4150f26fc1e801281b4c))
* define Conventional Commits PR titles for Release Please ([8608d74](https://github.com/stritti/ptz-simulator/commit/8608d74ff380a6764efe0c27abaed35b22abdb07))
* define Conventional Commits PR titles for Release Please ([c65cf7c](https://github.com/stritti/ptz-simulator/commit/c65cf7c1d991b397c0beaf569790d139c5f975b5))
* generalize simulator documentation ([2ea35e0](https://github.com/stritti/ptz-simulator/commit/2ea35e00d474f38eed4ff349aa36a38abb2f7491))
