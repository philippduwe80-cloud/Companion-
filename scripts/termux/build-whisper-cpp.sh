#!/data/data/com.termux/files/usr/bin/sh
# whisper.cpp nativ in Termux bauen und Modelle laden (M1.1-Messung).
# Verwendung:  sh scripts/termux/build-whisper-cpp.sh [Modelle …]
#              Standard-Modelle: base small (mehrsprachig, für Deutsch)
#
# Was das Skript ändert (nur im Termux-Benutzerbereich, kein Root):
#   1. installiert git, cmake, clang, make über pkg
#   2. klont whisper.cpp nach $WHISPER_DIR (Standard ~/whisper.cpp)
#   3. baut whisper-cli und whisper-server (Release) und lädt die ggml-Modelle
#      (base ca. 150 MB, small ca. 470 MB) nach $WHISPER_DIR/models
set -eu
WHISPER_DIR="${WHISPER_DIR:-$HOME/whisper.cpp}"
WHISPER_REF="${WHISPER_REF:-master}"
MODELS="${*:-base small}"

pkg install -y git cmake clang make

if [ -d "$WHISPER_DIR/.git" ]; then
    git -C "$WHISPER_DIR" fetch --depth 1 origin "$WHISPER_REF"
    git -C "$WHISPER_DIR" checkout FETCH_HEAD
else
    git clone --depth 1 --branch "$WHISPER_REF" \
        https://github.com/ggml-org/whisper.cpp "$WHISPER_DIR"
fi

cd "$WHISPER_DIR"
# Ohne OpenMP: unter Termux stabiler (siehe docs/TESTING.md).
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DGGML_NO_OPENMP=ON
cmake --build build -j "$(nproc)" --target whisper-cli whisper-server

for model in $MODELS; do
    [ -s "models/ggml-$model.bin" ] || sh models/download-ggml-model.sh "$model"
done

echo
echo "whisper.cpp $(git rev-parse --short HEAD) gebaut: $WHISPER_DIR/build/bin/whisper-cli, whisper-server"
ls -la models/ggml-*.bin
