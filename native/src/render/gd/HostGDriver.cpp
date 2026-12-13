#include "render/gd/HostGDriver.h"

namespace gd {

namespace {
RendererFacts g_facts;
bool g_softwareRendering = false;
std::uint32_t g_onlyTexture = 0;
}  // namespace

void SetRendererFacts(const RendererFacts& facts) { g_facts = facts; g_facts.valid = true; }
const RendererFacts& CurrentRendererFacts() { return g_facts; }

void cHostGDriver::SetSoftwareRendering(bool on) { g_softwareRendering = on; }
bool cHostGDriver::SoftwareRendering() { return g_softwareRendering; }
void cHostGDriver::SetDebugOnlyTexture(std::uint32_t id) { g_onlyTexture = id; }
std::uint32_t cHostGDriver::DebugOnlyTexture() { return g_onlyTexture; }

}  // namespace gd
