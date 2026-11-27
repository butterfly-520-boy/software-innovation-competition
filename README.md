# DigitalSelection

An Android app and Python backend for comparing digital products and reviewing their supporting evidence.

| Path | Contents |
| --- | --- |
| Android | Kotlin and Jetpack Compose app in [android](android/) |
| Backend | FastAPI services, OpenAPI contract and tests in [api-contract](api-contract/) |
| Deployment | Docker Compose and local configuration templates in [deploy](deploy/) |

## Local development

Clone with the native dependency:

```powershell
git clone --recurse-submodules https://github.com/butterfly-520-boy/software-innovation-competition.git
```

For an existing clone, run `git submodule update --init --recursive`. The Android CMake project uses pinned llama.cpp source for offline inference. Download model weights separately through the app if needed.

From the repository root, start the mock backend:

```powershell
python -m venv .venv-contract
./.venv-contract/Scripts/python.exe -m pip install -r api-contract/requirements-lock.txt
./.venv-contract/Scripts/python.exe -m uvicorn mock_api:app --app-dir api-contract --host 127.0.0.1 --port 8765
```

Open `android/` in Android Studio. For a USB-connected device, run `adb reverse tcp:8765 tcp:8765` before launching the debug app. See the [deployment guide](deploy/README.md) for local services and configuration.
