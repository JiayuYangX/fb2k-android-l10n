# 每条命令都在仓库根目录执行；`make` 不可用时直接照抄右侧
APK ?= foobar2000-mobile.apk
LANG ?= zh_CN

.PHONY: help key fetch scan preview build lint verify test clean

help:
	@echo "make key                    生成 keystore.p12（只需一次，务必备份）"
	@echo "make fetch                  按 fb2k.json 下载官方 APK 到 src/"
	@echo "make scan  APK=xxx.apk      扫描 APK，更新 po/$(LANG).po"
	@echo "make preview                生成 build/preview.html 对照表"
	@echo "make build APK=xxx.apk      出包 → build/*.apk"
	@echo "make verify APK=build/x.apk 校验签名 + 译文宽度"
	@echo "make test  APK=build/x.apk  装到已连接设备并截图"

key:
	python -m fb2kl10n key

fetch:
	python -m fb2kl10n fetch

scan:
	python -m fb2kl10n scan --apk $(APK) --lang $(LANG)

preview:
	python -m fb2kl10n preview --lang $(LANG)

build:
	python -m fb2kl10n build --apk $(APK) --lang $(LANG)

lint:
	python -m fb2kl10n lint

verify:
	python -m fb2kl10n verify $(APK) --lang $(LANG)

test:
	python -m fb2kl10n test $(APK)

clean:
	rm -rf build
