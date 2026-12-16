# Roy Finger Tracking Research

[日本語](README.ja.md) · [Research notes](reports/README.md) · [Specification](pinky-lab/alpha/SPEC_ALPHA_0_2.md)

## Roy Assist development has ended

December 16, 2026

[Valve’s SteamOS 0.5.12 Beta for Steam Frame notes](https://store.steampowered.com/news/app/4165890/view/687524885344290655) describe a controller firmware update to the adaptive filter for capacitive finger tracking. It makes better use of the available motion range and addresses some cases where a finger would stop just short of opening or closing fully.

Stock tracking already worked well for me. After this update, I was struck by how closely the virtual fingers followed my movements. Results may vary with hand size and grip. In my own setup, I no longer see a need for extra little-finger correction, so I’m ending Roy Assist development and testing.

**I’ll focus on [Roy Controller Finger Smoother](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother) and continue improving jitter reduction and usability.** [v1.0.3](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/releases/tag/v1.0.3) remains the current stable release.

Thank you to everyone who took an interest. The code and research notes will remain available for reference.

### Returning to stable

This preview is archived. Please avoid new installations. Disable preview auto-start and quit Roy Assist, VRChat and SteamVR. Follow the [rollback guide](https://github.com/ShigemoriYuuya/roy-controller-finger-smoother/blob/preview-1.1.0-1/release/START.md#english) and run .\Switch.ps1 Restore in the original extracted folder **before deleting it**. Restore the previous stable auto-start preference after verification. The local-recovery folder is specific to your installation. Downloading the ZIP again cannot recreate it.

---

## Historical documentation · Contributions and testing are closed

Can a person with small hands make a fist without squeezing a Steam Frame controller harder? We study ring and little finger tracking on Roy controllers, especially when a comfortable grip leaves a virtual finger partly open.

**Experimental source release · Windows x64 · Alpha 0.2A**

## AI disclosure

The maintainer sets the goals, operates the hardware and reports how it feels. **This project relies on AI for all programming.** [Claude](https://github.com/claude) handled much of the implementation, analysis, testing and reporting. [OpenAI Codex](https://github.com/codex) worked on design, review, prototype code, integration and publication. Independent reproduction and corrections are welcome.

## How it works

1. The driver smooths the incoming skeleton using the existing Finger Smoother filters.
2. For each selected joint, the assist projects the rotation onto its bend axis. Dead zone and correction strength are independent. A standard reference works immediately. A ten-second calibration estimates personal range of motion.
3. The driver limits the change to ±10° per joint. Only joints 17–19 and 22–24 in the WithoutController range are eligible. Auxiliary bones retain their smoothed values. Alignment after correction remains an open question.

The first hardware trial measured a peak change of 7.064° on the selected right little finger. The other three monitored fingers showed zero added change. The tester already had reliable gestures and could not tell a difference. **Benefit for people with an incomplete grip remains unproven.**

## Explore without a headset

Use Python 3.12 with Tk and run the synthetic checks from PowerShell.

```powershell
cd pinky-lab
python -B -m unittest test_alpha_session test_alpha_gui test_alpha_vectors
python -B alpha_vectors.py check
```

For C++ checks install Git and Visual Studio 2022 with x64 C++ tools, Windows SDK and CMake. The first build fetches pinned dependencies. These commands build under `out/` and use a test-only shared memory channel. They do not register a driver or start SteamVR.

```powershell
python -B build_alpha.py
python -B -m unittest test_alpha_session test_alpha_gui test_alpha_e2e test_alpha_vectors
python -B alpha_vectors.py check
```

**Hardware boundary.** Alpha replaces the normal driver registration. Never register both. Global OFF disables the added assist while smoothing continues. Restoring normal operation requires restoring the original registration with SteamVR stopped. The latest candidate needs hardware verification. Review [known issues](reports/README.md#current-limitations) before considering a live trial.

## Repository map

| Path | Contents |
|---|---|
| [Design](pinky-lab/DESIGN.md) · [Calibration](pinky-lab/CALIBRATION.md) | Earlier models and alternatives, in Japanese |
| [Research index](reports/README.md) | Results, failed hypotheses, corrections and open questions |
| [C++ assist](pinky-lab/alpha/driver.hpp) · [Session](pinky-lab/alpha_session.py) · [UI](pinky-lab/alpha_gui.py) | Current experimental path |
| [Test vectors](pinky-lab/alpha/vectors) | Synthetic inputs and expected outputs |
| [Driver](driver) · [Shared layout](shared) | Baseline copied by the research build. Building this folder alone omits the assist |
| [Lab](pinky-lab) · [Analysis scripts](reports/evidence) | Probes and historical diagnostics, some requiring private recordings |
| [Legacy](legacy) | Earlier prototype and tests excluded from the Alpha build |

[MIT](LICENSE) for software · CC BY 4.0 for research writing · CC0 for synthetic fixtures. See [license scope](LICENSING.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
