# The Windows build image: llvm-mingw (clang + libc++ for x86_64-w64-mingw32; the decompiled classes assert libc++'s layouts)
# with the game's libraries built for Windows from pinned sources into /opt/deps and linked statically: SDL3, the movie-only
# FFmpeg, zlib, libpng, FreeType, libjpeg-turbo, mpg123 and libepoxy.
FROM docker.io/mstorsjo/llvm-mingw:20251202
ARG SDL3_TAG=release-3.4.22
ARG FFMPEG_TAG=n8.1.4
ARG ZLIB_TAG=v1.3.2
ARG PNG_TAG=v1.6.59
ARG FREETYPE_TAG=VER-2-15-0
ARG JPEG_TAG=3.2.1
ARG MPG123_VERSION=1.34.1
ARG EPOXY_TAG=1.5.10
ENV TRIPLE=x86_64-w64-mingw32 PREFIX=/opt/deps
SHELL ["/bin/bash", "-c"]   # bash: printf below writes \x27 quotes for the meson cross file
RUN apt-get update -q && apt-get install -y -q --no-install-recommends git cmake ninja-build pkg-config nasm meson xxd wget bzip2 python3 \
 && rm -rf /var/lib/apt/lists/*
# a CMake toolchain file for the cross builds
RUN printf 'set(CMAKE_SYSTEM_NAME Windows)\nset(CMAKE_SYSTEM_PROCESSOR x86_64)\nset(CMAKE_C_COMPILER %s-clang)\nset(CMAKE_CXX_COMPILER %s-clang++)\nset(CMAKE_RC_COMPILER %s-windres)\nset(CMAKE_FIND_ROOT_PATH %s)\nset(CMAKE_FIND_ROOT_PATH_MODE_PROGRAM NEVER)\nset(CMAKE_FIND_ROOT_PATH_MODE_LIBRARY ONLY)\nset(CMAKE_FIND_ROOT_PATH_MODE_INCLUDE ONLY)\n' \
      $TRIPLE $TRIPLE $TRIPLE $PREFIX > /opt/mingw.cmake \
 && printf '[binaries]\nc = \x27%s-clang\x27\ncpp = \x27%s-clang++\x27\nar = \x27%s-ar\x27\nstrip = \x27%s-strip\x27\nwindres = \x27%s-windres\x27\npkg-config = \x27pkg-config\x27\n[host_machine]\nsystem = \x27windows\x27\ncpu_family = \x27x86_64\x27\ncpu = \x27x86_64\x27\nendian = \x27little\x27\n' \
      $TRIPLE $TRIPLE $TRIPLE $TRIPLE $TRIPLE > /opt/mingw.meson
ENV PKG_CONFIG_LIBDIR=/opt/deps/lib/pkgconfig PKG_CONFIG_SYSROOT_DIR=/
ARG CM="-G Ninja -DCMAKE_TOOLCHAIN_FILE=/opt/mingw.cmake -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/opt/deps -DBUILD_SHARED_LIBS=OFF"
RUN git clone -q --depth 1 --branch ${ZLIB_TAG} https://github.com/madler/zlib.git /src/zlib \
 && cmake -S /src/zlib -B /src/zlib/b $CM -DZLIB_BUILD_EXAMPLES=OFF && cmake --build /src/zlib/b -j 8 && cmake --install /src/zlib/b \
 && rm -f /opt/deps/lib/libz.dll.a /opt/deps/bin/*zlib*.dll /opt/deps/bin/libz*.dll && cp /opt/deps/lib/libzs.a /opt/deps/lib/libz.a && rm -rf /src/zlib
RUN git clone -q --depth 1 --branch ${PNG_TAG} https://github.com/pnggroup/libpng.git /src/png \
 && cmake -S /src/png -B /src/png/b $CM -DPNG_SHARED=OFF -DPNG_TESTS=OFF -DPNG_TOOLS=OFF && cmake --build /src/png/b -j 8 && cmake --install /src/png/b && rm -rf /src/png
RUN git clone -q --depth 1 --branch ${FREETYPE_TAG} https://gitlab.freedesktop.org/freetype/freetype.git /src/ft \
 && cmake -S /src/ft -B /src/ft/b $CM -DFT_DISABLE_HARFBUZZ=ON -DFT_DISABLE_BROTLI=ON -DFT_DISABLE_BZIP2=ON -DFT_REQUIRE_PNG=ON -DFT_REQUIRE_ZLIB=ON \
 && cmake --build /src/ft/b -j 8 && cmake --install /src/ft/b && rm -rf /src/ft
RUN git clone -q --depth 1 --branch ${JPEG_TAG} https://github.com/libjpeg-turbo/libjpeg-turbo.git /src/jpeg \
 && cmake -S /src/jpeg -B /src/jpeg/b $CM -DENABLE_SHARED=OFF -DWITH_TURBOJPEG=OFF && cmake --build /src/jpeg/b -j 8 && cmake --install /src/jpeg/b && rm -rf /src/jpeg
RUN wget -qO /tmp/mpg123.tar.bz2 https://www.mpg123.de/download/mpg123-${MPG123_VERSION}.tar.bz2 && mkdir -p /src && tar -C /src -xjf /tmp/mpg123.tar.bz2 \
 && cd /src/mpg123-${MPG123_VERSION} && ./configure --host=$TRIPLE --prefix=/opt/deps --disable-shared --enable-static --disable-components --enable-libmpg123 \
 && make -j8 && make install && cd / && rm -rf /src/mpg123-* /tmp/mpg123.tar.bz2
RUN git clone -q --depth 1 --branch ${EPOXY_TAG} https://github.com/anholt/libepoxy.git /src/epoxy \
 && meson setup /src/epoxy/b /src/epoxy --cross-file /opt/mingw.meson --prefix=/opt/deps --default-library=static -Dtests=false -Degl=no \
 && ninja -C /src/epoxy/b -j 8 install && rm -rf /src/epoxy
RUN git clone -q --depth 1 --branch ${SDL3_TAG} https://github.com/libsdl-org/SDL.git /src/SDL \
 && cmake -S /src/SDL -B /src/SDL/b $CM -DSDL_SHARED=OFF -DSDL_STATIC=ON -DSDL_TESTS=OFF -DSDL_EXAMPLES=OFF \
 && cmake --build /src/SDL/b -j 8 && cmake --install /src/SDL/b && rm -rf /src/SDL
RUN git clone -q --depth 1 --branch ${FFMPEG_TAG} https://github.com/FFmpeg/FFmpeg.git /src/ffmpeg && cd /src/ffmpeg \
 && ./configure --prefix=/opt/deps --enable-cross-compile --target-os=mingw32 --arch=x86_64 --cross-prefix=$TRIPLE- --cc=$TRIPLE-clang \
      --disable-everything --disable-autodetect --disable-programs --disable-doc --disable-network --disable-shared --enable-static \
      --disable-avdevice --disable-avfilter --enable-demuxer=ea --enable-decoder=eamad,adpcm_ea_r1 --enable-swscale --enable-swresample \
 && make -j8 && make install && cd / && rm -rf /src/ffmpeg
# The Vulkan driver (phase 20): the Khronos headers, pinned (the loader is opened at run time through SDL, never linked), and
# glslang's glslangValidator for its shaders.
RUN apt-get update -q && apt-get install -y -q --no-install-recommends glslang-tools git ca-certificates && rm -rf /var/lib/apt/lists/* \
 && git clone -q --depth 1 --branch vulkan-sdk-1.4.363.0 https://github.com/KhronosGroup/Vulkan-Headers.git /src/vkh \
 && mkdir -p /opt/deps/include && cp -r /src/vkh/include/vulkan /src/vkh/include/vk_video /opt/deps/include/ && rm -rf /src/vkh
