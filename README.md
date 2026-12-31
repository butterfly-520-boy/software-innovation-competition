# DigitalSelection

An Android app and Python backend for comparing digital products and reviewing their supporting evidence.

| Path | Contents |
| --- | --- |
| Android | Kotlin and Jetpack Compose app in [android](android/) |
| Backend | FastAPI services, OpenAPI contract and tests in [api-contract](api-contract/) |
| Deployment | Docker Compose and local configuration templates in [deploy](deploy/) |

## Current progress

The Android build is **1.0.0-rc.1** (code 52), a local regional-competition candidate, not an accepted public release. See the [candidate handoff and freeze gates](项目工程文档/48-区域赛候选交付与冻结门槛.md), [chart verification](项目工程文档/47-图表逐点读数与交互性能.md), [multi-turn verification](项目工程文档/46-多轮选购与场景对照.md), and [source coverage](项目工程文档/45-真实来源覆盖与专业指标.md).

## Local development

Clone with the native dependency:

```powershell
git clone --recurse-submodules https://github.com/butterfly-520-boy/software-innovation-competition.git
```

For an existing clone, run `git submodule update --init --recursive`. The Android CMake project uses pinned llama.cpp source for offline inference. Download model weights separately through the app if needed.

For the live app, start MySQL and Redis using the [deployment guide](deploy/README.md), then select **启动后端（API＋Worker＋Agent＋本地模型）** in VS Code. The debug app defaults to the local API on port 8765.

### Mock backend

From the repository root, start the mock backend to reproduce the example scenarios.

```powershell
python -m venv .venv-contract
./.venv-contract/Scripts/python.exe -m pip install -r api-contract/requirements-lock.txt
./.venv-contract/Scripts/python.exe -m uvicorn mock_api:app --app-dir api-contract --host 127.0.0.1 --port 8765
```

Open `android/` in Android Studio. For a USB-connected device, run `adb reverse tcp:8765 tcp:8765` before launching the debug app. See the [deployment guide](deploy/README.md) for local services and configuration.
