#!/bin/bash
# Builds the deliberately broken test drivers and the innocent decoys on Linux, and signs them with a
# throwaway certificate made on the spot. FOR A THROWAWAY TEST VM ONLY. Never load one on a real PC.
#
# Needs: gcc-mingw-w64-x86-64, osslsigncode, openssl.      ./build.sh OUTPUT_DIR
# In the VM, from an administrator prompt:  bcdedit /set testsigning on   then restart, then for each
# file:  sc create zleak1 type= kernel start= demand binPath= C:\path\zleak1.sys
set -e
here=$(cd "$(dirname "$0")" && pwd); out=${1:-.}; mkdir -p "$out"; cd "$out"
[ -f key.pem ] || openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 30 \
    -subj "/CN=zombie-alarm planted bug TEST ONLY" -addext "extendedKeyUsage=codeSigning" -addext "keyUsage=digitalSignature"
build() {
    x86_64-w64-mingw32-gcc -O1 -Wall -DZLEAK_MODE="$1" -I/usr/share/mingw-w64/include/ddk -ffreestanding -fno-stack-protector \
        -nostdlib -nostartfiles -shared -s -Wl,--subsystem,native -Wl,--entry,DriverEntry -Wl,--nxcompat -Wl,--dynamicbase \
        -Wl,--exclude-all-symbols -Wl,--file-alignment,0x1000 -Wl,--section-alignment,0x1000 -o "$2.unsigned.sys" "$here/zleak.c" -lntoskrnl -lhal
    osslsigncode sign -certs cert.pem -key key.pem -h sha256 -in "$2.unsigned.sys" -out "$2.new.sys" && mv -f "$2.new.sys" "$2.sys"
}
build 1 zleak1; build 2 zleak2; build 3 zleak3; build 4 zleak4
build 11 zdecoy1; build 12 zdecoy2; build 13 zdecoy3
