# DigitalSelection

An Android app and Python backend for comparing digital products and reviewing their supporting evidence.

| Path | Contents |
| --- | --- |
| Android | Kotlin and Jetpack Compose app in [android](android/) |
| Backend | FastAPI services, OpenAPI contract and tests in [api-contract](api-contract/) |
| Deployment | Docker Compose and local configuration templates in [deploy](deploy/) |

## Current progress

The development build is `0.21.0-agent` (version code 47). See the [shopping agent record](项目工程文档/42-自然语言选购与主动补查.md) for preference extraction, evidence-based trade-offs and bounded source checks. The [offline evaluation](项目工程文档/41-区域赛配置核价与同题核查.md) and the [previous K70 acceptance](项目工程文档/38-当前版本进度与真机验收.md) cover earlier builds. This build awaits device testing.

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
