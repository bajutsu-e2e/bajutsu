# The reset isolation probe's app (BE-0592). One source file needs no Xcode project: swiftc builds
# it, and the Simulator reads its entitlements from the binary's __entitlements section.
#   make -C demos/reset-fixture build   # -> build/ResetFixture.app
APP = build/ResetFixture.app

.PHONY: build clean

build:
	mkdir -p $(APP)
	cp Info.plist $(APP)/Info.plist
	xcrun -sdk iphonesimulator swiftc -parse-as-library -target $(shell uname -m)-apple-ios18.0-simulator \
		-Xlinker -sectcreate -Xlinker __TEXT -Xlinker __entitlements -Xlinker Entitlements.plist \
		Fixture.swift -o $(APP)/ResetFixture
	codesign --force --sign - $(APP)

clean:
	rm -rf build
