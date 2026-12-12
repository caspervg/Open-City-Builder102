# The musl release build image (Alpine 3.22): the same pinned SDL3 and movie-only FFmpeg as build.Containerfile, clang 20 with
# a static libc++; the game it builds runs on musl distributions (Alpine, Void musl, Chimera).
FROM docker.io/library/alpine:3.22
ARG SDL3_TAG=release-3.4.22
ARG FFMPEG_TAG=n8.1.4
RUN apk add --no-cache bash findutils file wget bzip2 git make cmake samurai pkgconf xxd nasm python3 clang20 lld llvm20 libc++-dev libc++-static \
      linux-headers libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxi-dev libxscrnsaver-dev libxfixes-dev libxtst-dev \
      libxkbcommon-dev wayland-dev wayland-protocols libdecor-dev mesa-dev libdrm-dev dbus-dev eudev-dev \
      alsa-lib-dev pulseaudio-dev pipewire-dev ibus-dev \
      libepoxy-dev freetype-dev libpng-dev zlib-dev libjpeg-turbo-dev libjpeg-turbo-static mpg123-dev \
 && ln -sf /usr/bin/clang-20 /usr/local/bin/clang && ln -sf /usr/bin/clang++-20 /usr/local/bin/clang++ \
 && ln -sf /usr/lib/llvm20/bin/llvm-ar /usr/local/bin/ar && ln -sf /usr/lib/llvm20/bin/llvm-objcopy /usr/local/bin/objcopy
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
ENV PKG_CONFIG_PATH=/opt/deps/lib/pkgconfig:/opt/deps/lib64/pkgconfig
