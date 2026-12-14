// The common head of the three ambience filter interfaces (state, cell and occupant filters, interface id 0x4a40074c):
// cIGZUnknown, then Init [3] and Shutdown [4]. cSC4AudioAmbienceLayer holds every filter through it.
#pragma once
#include <cstdint>

#include "gz/cIGZUnknown.h"

namespace SC4Audio {

constexpr std::uint32_t kGZIID_cIAmbienceFilterBase = 0x4a40074c;

class cIAmbienceFilterBase : public cIGZUnknown {
public:
    virtual bool Init() = 0;      // [3]
    virtual bool Shutdown() = 0;  // [4]
};

}  // namespace SC4Audio
