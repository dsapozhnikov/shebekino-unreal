# Рыжик на Нежеголи для Unreal Engine

Первый игровой квартал включает площадь Химиков, Дворец культуры, Коммунальный переулок и школу искусств. Игрок начинает у площади. Клавиши WASD и стрелки управляют движением, мышь поворачивает камеру. Подсказка показывает направление до ступеней школы.

Геометрия квартала хранится в `Content/Route/Quarter.json`. Размеры и положения заданы в метрах. Модуль `Shebekino` размещает объекты при запуске карты и переводит положения в сантиметры Unreal. Ресурсы версии v34 и происхождение картографических данных описаны в [репозитории исходной игры](https://github.com/Swarogfrinan/shebekino-game). Картографические данные © OpenStreetMap contributors, [ODbL 1.0](https://www.openstreetmap.org/copyright).

## Сборка для браузера на Windows

Для C++-проекта нужны Unreal Engine 5.9 Preview с платформой Wasm, инструменты сборки Visual Studio с C++ и Windows SDK, а также активированный Emscripten 6.0.10. При установке движка и emsdk в соседние с проектом каталоги `UE_5.9` и `emsdk` запустите в PowerShell из каталога проекта

```powershell
.\Build-Web.ps1
```

Для другой раскладки укажите `-EngineRoot` и `-SdkRoot`. Сценарий проверяет SDK через Turnkey, собирает конфигурацию Shipping и проверяет архив. После сборки запустите `BuildOutput\Play_Shebekino.bat`, чтобы открыть игру через локальный веб-сервер. Для публикации используется каталог `BuildOutput\Wasm`. Требования к HTTPS, заголовкам изоляции и раздаче файлов приведены в [документации Epic](https://dev.epicgames.com/documentation/unreal-engine/packaging-your-project-for-webassembly?lang=en-US).
