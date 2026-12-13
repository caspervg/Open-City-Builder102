# The release build image: Ubuntu 22.04 (glibc 2.35, so the game runs on Debian 12+, Ubuntu 22.04+, Fedora 36+ and SteamOS),
# clang + libc++ from apt.llvm.org, and the libraries the game links statically built from pinned sources into /opt/deps:
# SDL3 (it loads X11 / Wayland / audio at run time) and an FFmpeg with only what the game movies use.
FROM docker.io/library/ubuntu:22.04
ARG LLVM=20
ARG SDL3_TAG=release-3.4.22
ARG FFMPEG_TAG=n8.1.4
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update -q && apt-get install -y -q --no-install-recommends ca-certificates wget bzip2 gnupg lsb-release software-properties-common \
      git make cmake ninja-build pkg-config xxd nasm python3 \
      libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxi-dev libxss-dev libxfixes-dev libxtst-dev libxkbcommon-dev \
      libwayland-dev wayland-protocols libdecor-0-dev libegl-dev libgl-dev libgles-dev libdrm-dev libgbm-dev libdbus-1-dev libudev-dev \
      libasound2-dev libpulse-dev libpipewire-0.3-dev libibus-1.0-dev \
      libepoxy-dev libfreetype-dev libpng-dev libjpeg-turbo8-dev libmpg123-dev zlib1g-dev \
 && wget -qO /tmp/llvm.sh https://apt.llvm.org/llvm.sh && bash /tmp/llvm.sh ${LLVM} && rm /tmp/llvm.sh \
 && apt-get install -y -q --no-install-recommends libc++-${LLVM}-dev libc++abi-${LLVM}-dev \
 && ln -sf /usr/bin/clang-${LLVM} /usr/local/bin/clang && ln -sf /usr/bin/clang++-${LLVM} /usr/local/bin/clang++ \
 && ln -sf /usr/bin/llvm-ar-${LLVM} /usr/local/bin/ar && rm -rf /var/lib/apt/lists/*
RUN git clone -q --depth 1 --branch ${SDL3_TAG} https://github.com/libsdl-org/SDL.git /src/SDL \
 && cmake -S /src/SDL -B /src/SDL/build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_C_COMPILER=clang -DCMAKE_INSTALL_PREFIX=/opt/deps \
      -DSDL_SHARED=OFF -DSDL_STATIC=ON -DSDL_STATIC_PIC=ON -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF -DSDL_INSTALL_TESTS=OFF \
      -DSDL_X11=ON -DSDL_WAYLAND=ON -DSDL_WAYLAND_LIBDECOR=ON -DSDL_PIPEWIRE=ON -DSDL_PULSEAUDIO=ON -DSDL_ALSA=ON -DSDL_IBUS=ON \
 && cmake --build /src/SDL/build -j 8 && cmake --install /src/SDL/build && rm -rf /src/SDL
# mpg123 as a static library (Ubuntu's package has only the shared one)
ARG MPG123_VERSION=1.34.1
RUN wget -qO /tmp/mpg123.tar.bz2 https://www.mpg123.de/download/mpg123-${MPG123_VERSION}.tar.bz2 && mkdir -p /src && tar -C /src -xjf /tmp/mpg123.tar.bz2 \
 && cd /src/mpg123-${MPG123_VERSION} && CC=clang ./configure --prefix=/opt/deps --disable-shared --enable-static --with-pic --disable-components --enable-libmpg123 >/dev/null \
 && make -j8 >/dev/null && make install >/dev/null && cd / && rm -rf /src/mpg123-* /tmp/mpg123.tar.bz2
RUN git clone -q --depth 1 --branch ${FFMPEG_TAG} https://github.com/FFmpeg/FFmpeg.git /src/ffmpeg && cd /src/ffmpeg \
 && ./configure --prefix=/opt/deps --cc=clang --disable-everything --disable-autodetect --disable-programs --disable-doc \
      --disable-network --disable-shared --enable-static --enable-pic --disable-avdevice --disable-avfilter \
      --enable-demuxer=ea --enable-decoder=eamad,adpcm_ea_r1 --enable-swscale --enable-swresample \
 && make -j8 && make install && cd / && rm -rf /src/ffmpeg
# The AppImage tools (the Steam Deck artifact): appimagetool 1.9.1, checked by its digest, and the static type 2 runtime
# (no libfuse2 needed on the target).
RUN wget -qO /opt/appimagetool https://github.com/AppImage/appimagetool/releases/download/1.9.1/appimagetool-x86_64.AppImage \
 && echo "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0  /opt/appimagetool" | sha256sum -c - \
 && chmod +x /opt/appimagetool \
 && wget -qO /opt/runtime-x86_64 https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 \
 && sha256sum /opt/runtime-x86_64 > /opt/runtime-x86_64.sha256
ENV PKG_CONFIG_PATH=/opt/deps/lib/pkgconfig:/opt/deps/lib/x86_64-linux-gnu/pkgconfig
# appimagetool needs file(1)
RUN apt-get update -q && apt-get install -y -q --no-install-recommends file && rm -rf /var/lib/apt/lists/*
# The Vulkan driver (phase 20): the Khronos headers, pinned (the loader is opened at run time through SDL, never linked), and
# glslang's glslangValidator for its shaders.
RUN apt-get update -q && apt-get install -y -q --no-install-recommends glslang-tools git ca-certificates && rm -rf /var/lib/apt/lists/* \
 && git clone -q --depth 1 --branch vulkan-sdk-1.4.363.0 https://github.com/KhronosGroup/Vulkan-Headers.git /src/vkh \
 && mkdir -p /opt/deps/include && cp -r /src/vkh/include/vulkan /src/vkh/include/vk_video /opt/deps/include/ && rm -rf /src/vkh
