# DigitalSelection

An Android app and Python backend for comparing digital products and reviewing their supporting evidence.

| Path | Contents |
| --- | --- |
| Android | Kotlin and Jetpack Compose app in [android](android/) |
| Backend | FastAPI services, OpenAPI contract and tests in [api-contract](api-contract/) |
| Deployment | Docker Compose and local configuration templates in [deploy](deploy/) |

## Current progress

The Android/API versions are **1.0.0-rc.2** (Android code 53), a local regional-competition candidate, not a publicly released or physically accepted 1.0.0. This candidate is built from one explicit Git commit, with that commit embedded in the APK. See the earlier [freeze gates](项目工程文档/48-区域赛候选交付与冻结门槛.md), [six-category source verification](项目工程文档/49-六品类真实来源与专业指标验收.md), [agent verification](项目工程文档/50-选购Agent多轮语义与证据决策验收.md) and the [candidate reproduction instructions](deploy/README.md).

## Local development

Clone with the native dependency:

```powershell
git clone --recurse-submodules <authorized-repository-url>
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
