CXX ?= c++
CXXFLAGS ?= -O3 -ffp-contract=off -Wall -Wextra -Wpedantic
PYTHON ?= python3

ifeq ($(shell uname -s),Darwin)
LIB = libpapyrus.dylib
SHARED_FLAG = -dynamiclib
else
LIB = libpapyrus.so
SHARED_FLAG = -shared
endif

.PHONY: all test demo clean
all: $(LIB)

$(LIB): flatten.cpp
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -std=c++17 -fPIC $(SHARED_FLAG) $< -o $@

test: $(LIB)
	$(PYTHON) -m unittest discover -s tests -v

demo: $(LIB)
	$(PYTHON) demo.py

clean:
	$(RM) libpapyrus.dylib libpapyrus.so
