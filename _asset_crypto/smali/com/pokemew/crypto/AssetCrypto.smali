.class public final Lcom/pokemew/crypto/AssetCrypto;
.super Ljava/lang/Object;
.source "AssetCrypto.java"

# static fields
.field private static volatile sLoaded:Z

# direct methods
.method static constructor <clinit>()V
    .locals 2

    const/4 v0, 0x0

    sput-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    :try_start_0
    const-string v1, "pm_asset"

    invoke-static {v1}, Ljava/lang/System;->loadLibrary(Ljava/lang/String;)V

    const/4 v1, 0x1

    sput-boolean v1, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    goto :goto_0

    :catch_0
    sput-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    :goto_0
    return-void
.end method

.method private constructor <init>()V
    .locals 0

    invoke-direct {p0}, Ljava/lang/Object;-><init>()V

    return-void
.end method

.method public static decryptBytes([B)[B
    .locals 2
    .param p0, "data"    # [B
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Ljava/io/IOException;
        }
    .end annotation

    if-eqz p0, :cond_2

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-nez v0, :cond_0

    goto :goto_0

    :cond_0
    invoke-static {p0}, Lcom/pokemew/crypto/AssetCrypto;->nativeDecryptBytes([B)[B

    move-result-object v0

    if-eqz v0, :cond_1

    return-object v0

    :cond_1
    new-instance v0, Ljava/io/IOException;

    const-string v1, "PMAC decrypt failed (wrong key or corrupt header)"

    invoke-direct {v0, v1}, Ljava/io/IOException;-><init>(Ljava/lang/String;)V

    throw v0

    :cond_2
    :goto_0
    return-object p0
.end method

.method public static getActiveKeyId()I
    .locals 1

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v0, :cond_0

    invoke-static {}, Lcom/pokemew/crypto/AssetCrypto;->nativeGetActiveKeyId()I

    move-result v0

    return v0

    :cond_0
    const/4 v0, 0x0

    return v0
.end method

.method public static init()Z
    .locals 2

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-nez v0, :cond_0

    :try_start_0
    const-string v0, "pm_asset"

    invoke-static {v0}, Ljava/lang/System;->loadLibrary(Ljava/lang/String;)V

    const/4 v0, 0x1

    sput-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z
    :try_end_0
    .catch Ljava/lang/Throwable; {:try_start_0 .. :try_end_0} :catch_0

    goto :goto_0

    :catch_0
    const/4 v0, 0x0

    return v0

    :cond_0
    :goto_0
    invoke-static {}, Lcom/pokemew/crypto/AssetCrypto;->nativeInit()Z

    move-result v0

    return v0
.end method

.method public static initForLib(Ljava/lang/String;)Z
    .locals 1
    .param p0, "libBasename"    # Ljava/lang/String;

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-nez v0, :cond_0

    const/4 v0, 0x0

    return v0

    :cond_0
    invoke-static {p0}, Lcom/pokemew/crypto/AssetCrypto;->nativeInitForLib(Ljava/lang/String;)Z

    move-result v0

    return v0
.end method

.method public static isDevKey()Z
    .locals 1

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v0, :cond_0

    invoke-static {}, Lcom/pokemew/crypto/AssetCrypto;->nativeIsDevKey()Z

    move-result v0

    if-eqz v0, :cond_0

    const/4 v0, 0x1

    return v0

    :cond_0
    const/4 v0, 0x0

    return v0
.end method

.method public static isEncrypted([B)Z
    .locals 1
    .param p0, "data"    # [B

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v0, :cond_0

    if-eqz p0, :cond_0

    invoke-static {p0}, Lcom/pokemew/crypto/AssetCrypto;->nativeIsEncrypted([B)Z

    move-result v0

    if-eqz v0, :cond_0

    const/4 v0, 0x1

    return v0

    :cond_0
    const/4 v0, 0x0

    return v0
.end method

.method public static isHooked()Z
    .locals 1

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v0, :cond_0

    invoke-static {}, Lcom/pokemew/crypto/AssetCrypto;->nativeIsHooked()Z

    move-result v0

    if-eqz v0, :cond_0

    const/4 v0, 0x1

    return v0

    :cond_0
    const/4 v0, 0x0

    return v0
.end method

.method public static isLoaded()Z
    .locals 1

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    return v0
.end method

.method private static native nativeDecryptBytes([B)[B
.end method

.method private static native nativeGetActiveKeyId()I
.end method

.method private static native nativeInit()Z
.end method

.method private static native nativeInitForLib(Ljava/lang/String;)Z
.end method

.method private static native nativeIsDevKey()Z
.end method

.method private static native nativeIsEncrypted([B)Z
.end method

.method private static native nativeIsHooked()Z
.end method

.method private static native nativeSetRawBypass(Z)V
.end method

.method public static openAsset(Landroid/content/res/AssetManager;Ljava/lang/String;)Ljava/io/InputStream;
    .locals 5
    .param p0, "assetManager"    # Landroid/content/res/AssetManager;
    .param p1, "path"    # Ljava/lang/String;
    .annotation system Ldalvik/annotation/Throws;
        value = {
            Ljava/io/IOException;
        }
    .end annotation

    invoke-virtual {p0, p1}, Landroid/content/res/AssetManager;->open(Ljava/lang/String;)Ljava/io/InputStream;

    move-result-object v0

    :try_start_0
    new-instance v1, Ljava/io/ByteArrayOutputStream;

    invoke-direct {v1}, Ljava/io/ByteArrayOutputStream;-><init>()V

    const/16 v2, 0x2000

    new-array v2, v2, [B

    const/4 v4, 0x0

    :goto_0
    invoke-virtual {v0, v2}, Ljava/io/InputStream;->read([B)I

    move-result v3

    if-ltz v3, :cond_0

    invoke-virtual {v1, v2, v4, v3}, Ljava/io/ByteArrayOutputStream;->write([BII)V

    goto :goto_0

    :cond_0
    invoke-virtual {v1}, Ljava/io/ByteArrayOutputStream;->toByteArray()[B

    move-result-object v2
    :try_end_0
    .catchall {:try_start_0 .. :try_end_0} :catchall_0

    :try_start_1
    invoke-virtual {v0}, Ljava/io/InputStream;->close()V
    :try_end_1
    .catch Ljava/io/IOException; {:try_start_1 .. :try_end_1} :catch_0

    :catch_0
    sget-boolean v3, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v3, :cond_2

    invoke-static {v2}, Lcom/pokemew/crypto/AssetCrypto;->nativeDecryptBytes([B)[B

    move-result-object v2

    if-eqz v2, :cond_1

    goto :goto_1

    :cond_1
    new-instance v3, Ljava/io/IOException;

    new-instance v4, Ljava/lang/StringBuilder;

    invoke-direct {v4}, Ljava/lang/StringBuilder;-><init>()V

    const-string v1, "PMAC decrypt failed (wrong key or corrupt header): "

    invoke-virtual {v4, v1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v4, p1}, Ljava/lang/StringBuilder;->append(Ljava/lang/String;)Ljava/lang/StringBuilder;

    invoke-virtual {v4}, Ljava/lang/StringBuilder;->toString()Ljava/lang/String;

    move-result-object v1

    invoke-direct {v3, v1}, Ljava/io/IOException;-><init>(Ljava/lang/String;)V

    throw v3

    :cond_2
    :goto_1
    new-instance v3, Ljava/io/ByteArrayInputStream;

    invoke-direct {v3, v2}, Ljava/io/ByteArrayInputStream;-><init>([B)V

    return-object v3

    :catchall_0
    move-exception v4

    :try_start_2
    invoke-virtual {v0}, Ljava/io/InputStream;->close()V
    :try_end_2
    .catch Ljava/io/IOException; {:try_start_2 .. :try_end_2} :catch_1

    :catch_1
    throw v4
.end method

.method public static setRawBypass(Z)V
    .locals 1
    .param p0, "enabled"    # Z

    sget-boolean v0, Lcom/pokemew/crypto/AssetCrypto;->sLoaded:Z

    if-eqz v0, :cond_0

    invoke-static {p0}, Lcom/pokemew/crypto/AssetCrypto;->nativeSetRawBypass(Z)V

    :cond_0
    return-void
.end method
