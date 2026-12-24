# Unlock Noël

- `server.py` : serveur local de synchronisation (`python3 server.py`).
- `ipad.html` : table de jeu iPad (Safari iOS 12).
- `Sources/index.html` : compagnon iPhone, embarqué dans l'app.
- `Sources/App.swift` + `project.yml` : wrapper WKWebView, généré par XcodeGen.
- `.github/workflows/build.yml` : construit `UnlockNoel.ipa` non signé (artifact téléchargeable).

Le fichier `Sources/index.html` est une copie de `index.html` : garder les deux synchronisés.
