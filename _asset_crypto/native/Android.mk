LOCAL_PATH := $(call my-dir)

include $(CLEAR_VARS)

LOCAL_MODULE    := pm_asset
LOCAL_SRC_FILES := \
    src/chacha20_poly1305.c \
    src/pmac_container.c \
    src/elf_plt_hook.c \
    src/pmac_io_hooks.c \
    src/pmac_jni.c

LOCAL_C_INCLUDES := \
    $(LOCAL_PATH)/include \
    $(LOCAL_PATH)/src

LOCAL_CFLAGS := \
    -std=c11 \
    -O2 \
    -Wall \
    -Wextra \
    -Werror \
    -Wno-unknown-pragmas \
    -fvisibility=hidden \
    -ffunction-sections \
    -fdata-sections \
    -DPMAC_TARGET_LIB=\"libKRgTbxlWh.so\"

ifeq ($(PMAC_SILENT_LOG),1)
    LOCAL_CFLAGS += -DPMAC_SILENT_LOG=1
endif
ifeq ($(PMAC_ALLOW_DEV_KEY),1)
    LOCAL_CFLAGS += -DPMAC_ALLOW_DEV_KEY=1
endif

LOCAL_LDFLAGS := \
    -Wl,--gc-sections \
    -Wl,--exclude-libs,ALL \
    -Wl,-z,relro \
    -Wl,-z,now \
    -Wl,-z,noexecstack \
    -Wl,-z,max-page-size=16384

LOCAL_LDLIBS := -llog -landroid -ldl

include $(BUILD_SHARED_LIBRARY)
