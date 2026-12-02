from pathlib import Path
import re, json

root = Path("architect/src/main/java/com/architect/client")
if not root.exists():
    root = Path("src/main/java/com/architect/client")
state = root / "ArchitectState.java"
client = root / "ArchitectClient.java"
screen = root / "ArchitectScreen.java"
renderer = root / "ArchitectRenderer.java"

s = state.read_text()
s = s.replace("import net.minecraft.util.math.BlockPos;", """import net.minecraft.util.math.BlockPos;
import net.minecraft.util.math.Direction;
import net.minecraft.util.math.Vec3d;
import net.minecraft.util.hit.BlockHitResult;
import net.minecraft.util.Hand;
import net.minecraft.block.Block;
import net.minecraft.registry.RegistryKey;
import net.minecraft.server.world.ServerWorld;
import net.minecraft.util.Identifier;
import net.minecraft.state.property.Property;
import net.minecraft.screen.slot.SlotActionType;""")
s = s.replace("    private boolean busy;", """    private boolean busy;
    public boolean autoPlace;
    private int autoPlaceCooldown;
    private int autoPlaceCursor;
    private int[] creativeQueue = new int[0];
    private int creativeCursor;
    private boolean creativeBuilding;""")
insert = r'''
    public void toggleAutoPlace() {
        autoPlace = !autoPlace;
        autoPlaceCursor = 0;
        message(autoPlace ? "Auto-place enabled for the focused layer" : "Auto-place paused", false);
    }

    public void tickAutoPlace(MinecraftClient mc) {
        if (!autoPlace || current == null || layers == null || layers.focus() < 0 ||
            mc.player == null || mc.world == null || mc.interactionManager == null) return;
        if (autoPlaceCooldown-- > 0) return;
        autoPlaceCooldown = 3;
        int layer = layers.focus();
        int total = current.volume();
        if (total == 0) return;
        BlockPos.Mutable target = new BlockPos.Mutable();
        for (int checked = 0; checked < Math.min(total, 5000); checked++) {
            int i = (autoPlaceCursor++ % total);
            int y = current.yOf(i);
            if (y != layer) continue;
            int paletteIndex = current.blocks[i];
            com.architect.core.schem.BlockState wanted = com.architect.core.schem.BlockState.parse(current.palette.get(paletteIndex));
            if (wanted.isAir()) continue;
            target.set(origin.getX() + current.xOf(i), origin.getY() + y, origin.getZ() + current.zOf(i));
            if (!mc.world.isChunkLoaded(target)) continue;
            net.minecraft.block.BlockState desired = resolve(wanted);
            if (desired == null || mc.world.getBlockState(target).equals(desired)) continue;
            if (!mc.player.getBlockPos().isWithinDistance(target, 5.0)) continue;
            var item = desired.getBlock().asItem();
            if (item == net.minecraft.item.Items.AIR) continue;
            int itemSlot = -1;
            for (int slot = 0; slot < 36; slot++) {
                var stack = mc.player.getInventory().getStack(slot);
                if (!stack.isEmpty() && stack.isOf(item)) { itemSlot = slot; break; }
            }
            if (itemSlot < 0) continue;
            int selected = mc.player.getInventory().selectedSlot;
            if (itemSlot != selected) {
                int containerSlot = itemSlot < 9 ? 36 + itemSlot : itemSlot;
                mc.interactionManager.clickSlot(mc.player.currentScreenHandler.syncId, containerSlot, selected, SlotActionType.SWAP, mc.player);
            }
            boolean attempted = false;
            for (Direction outside : Direction.values()) {
                BlockPos support = target.offset(outside);
                if (!mc.world.isChunkLoaded(support)) continue;
                Direction face = outside.getOpposite();
                if (!mc.world.getBlockState(support).isSideSolidFullSquare(mc.world, support, face)) continue;
                Vec3d hitPos = Vec3d.ofCenter(support).add(face.getOffsetX() * 0.5, face.getOffsetY() * 0.5, face.getOffsetZ() * 0.5);
                BlockHitResult hit = new BlockHitResult(hitPos, face, support, false);
                mc.interactionManager.interactBlock(mc.player, Hand.MAIN_HAND, hit);
                attempted = true;
                break;
            }
            if (attempted) return;
        }
    }

    public void startCreativeBuild(MinecraftClient mc) {
        if (current == null || mc.player == null || !mc.player.getAbilities().creativeMode) {
            message("Creative full build requires Creative mode", true);
            return;
        }
        if (!mc.isInSingleplayer() || mc.getServer() == null) {
            message("Full build is available only in singleplayer; multiplayer uses normal placement", true);
            return;
        }
        if (current.volume() > 2_000_000) {
            message("Schematic exceeds the 2,000,000-block safety limit", true);
            return;
        }
        creativeQueue = new int[current.volume()];
        int count = 0;
        for (int i = 0; i < current.blocks.length; i++) {
            var bs = com.architect.core.schem.BlockState.parse(current.palette.get(current.blocks[i]));
            if (!bs.isAir()) creativeQueue[count++] = i;
        }
        creativeQueue = Arrays.copyOf(creativeQueue, count);
        creativeCursor = 0;
        creativeBuilding = true;
        message("Creative build started: " + count + " blocks", false);
    }

    public void tickCreativeBuild(MinecraftClient mc) {
        if (!creativeBuilding || current == null || mc.getServer() == null || mc.world == null) return;
        final Schematic schematic = current;
        final BlockPos basePos = origin;
        final RegistryKey<net.minecraft.world.World> worldKey = mc.world.getRegistryKey();
        final int from = creativeCursor;
        final int to = Math.min(creativeQueue.length, from + 256);
        if (from >= to) {
            creativeBuilding = false;
            message("Creative build complete", false);
            return;
        }
        final int[] batch = Arrays.copyOfRange(creativeQueue, from, to);
        creativeCursor = to;
        mc.getServer().execute(() -> {
            ServerWorld serverWorld = mc.getServer().getWorld(worldKey);
            if (serverWorld == null) return;
            for (int i : batch) {
                var parsed = com.architect.core.schem.BlockState.parse(schematic.palette.get(schematic.blocks[i]));
                net.minecraft.block.BlockState state = resolve(parsed);
                if (state == null) continue;
                BlockPos pos = basePos.add(schematic.xOf(i), schematic.yOf(i), schematic.zOf(i));
                serverWorld.setBlockState(pos, state, Block.NOTIFY_ALL);
            }
        });
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static net.minecraft.block.BlockState resolve(com.architect.core.schem.BlockState parsed) {
        try {
            Identifier id = Identifier.of(parsed.name());
            var block = net.minecraft.registry.Registries.BLOCK.get(id);
            if (block == net.minecraft.block.Blocks.AIR && !parsed.name().equals("minecraft:air")) return null;
            net.minecraft.block.BlockState state = block.getDefaultState();
            for (var entry : parsed.props().entrySet()) {
                Property property = state.getBlock().getStateManager().getProperty(entry.getKey());
                if (property == null) continue;
                var value = property.parse(entry.getValue());
                if (value.isPresent()) state = state.with(property, (Comparable) value.get());
            }
            return state;
        } catch (RuntimeException ex) { return null; }
    }

'''
s = s.replace("    public static Map<String, Integer> inventoryCounts() {", insert + "    public static Map<String, Integer> inventoryCounts() {")
state.write_text(s)

c = client.read_text()
c = c.replace("            while (recalc.wasPressed()) st.recalculate();", """            while (recalc.wasPressed()) st.recalculate();
            st.tickAutoPlace(mc);
            st.tickCreativeBuild(mc);""")
client.write_text(c)

sc = screen.read_text()
sc = sc.replace("listBottom = height - 62;", "listBottom = height - 88;")
sc = sc.replace('''        btn("Close", width - 60, by, 50, b -> close());
        int ty = height - 50, tx = LIST_X;''', '''        btn("Close", width - 60, by, 50, b -> close());
        int ay = height - 76, ax = LIST_X;
        ax = btn("Auto-place focused layer", ax, ay, 142, b -> ArchitectState.I.toggleAutoPlace());
        btn("Creative: build all", ax, ay, 132, b -> ArchitectState.I.startCreativeBuild(client));
        int ty = height - 50, tx = LIST_X;''')
sc = sc.replace('''        renderBackground(c, mx, my, delta);
        c.drawTextWithShadow(textRenderer, "§bARCHITECT §7— schematics in .minecraft/architect/schematics", LIST_X, 6, 0xFFFFFFFF);''', '''        renderBackground(c, mx, my, delta);
        c.fill(0, 0, width, height, 0xD9080B12);
        c.fill(0, 0, 7, height, 0xFF8B5CF6);
        c.fill(12, 4, width - 12, height - 4, 0xE6101420);
        c.fill(18, 18, width - 18, 39, 0xFF171D2B);
        c.fill(18, 42, LIST_X + LIST_W + 8, listBottom + 8, 0xCC111827);
        c.fill(LIST_X + LIST_W + 14, 42, width - 18, listBottom + 8, 0xCC111827);
        c.drawTextWithShadow(textRenderer, "ARCHITECT", LIST_X, 6, 0xFFC4A7FF);
        c.drawTextWithShadow(textRenderer, "SCHEMATIC WORKSPACE  /  .minecraft/architect/schematics", LIST_X + 90, 6, 0xFF9AA7BC);''')
sc = sc.replace('''        if (!st.status.isEmpty())
            c.drawTextWithShadow(textRenderer, textRenderer.trimToWidth(st.status, width - 20), LIST_X, height - 62 + 4, st.statusError ? 0xFFFF6B6B : 0xFF8FE3A0);''', '''        if (!st.status.isEmpty())
            c.drawTextWithShadow(textRenderer, textRenderer.trimToWidth(st.status, width - 30), LIST_X, height - 86 + 4, st.statusError ? 0xFFFF7777 : 0xFF9FE6B2);
        c.drawTextWithShadow(textRenderer, "LIBRARY", LIST_X, 31, 0xFFB9C5D8);
        c.drawTextWithShadow(textRenderer, "DETAILS", LIST_X + LIST_W + 20, 31, 0xFFB9C5D8);
        c.drawTextWithShadow(textRenderer, "BUILD TOOLS", LIST_X, height - 88, 0xFFC4A7FF);''')
screen.write_text(sc)

r = renderer.read_text()
r = r.replace('''            if (drawn[0]++ >= cap) return false;
            double e = 0.002;''', '''            if (drawn[0]++ >= cap) return false;
            if (!have.equals(want) && drawn[0] <= 180) {
                net.minecraft.block.BlockState ghost = resolveModelState(s, i);
                if (ghost != null) {
                    m.push();
                    m.translate(wp.getX(), wp.getY(), wp.getZ());
                    mc.getBlockRenderManager().renderBlockAsEntity(ghost, m, ctx.consumers(),
                        net.minecraft.client.render.LightmapTextureManager.MAX_LIGHT_COORDINATE,
                        net.minecraft.client.render.OverlayTexture.DEFAULT_UV);
                    m.pop();
                }
            }
            double e = 0.002;''')
r = r.replace('''    /** Per-schematic palette caches so the hot loop never parses strings. */''', '''    private static net.minecraft.block.BlockState resolveModelState(Schematic s, int i) {
        try {
            BlockState parsed = BlockState.parse(s.palette.get(s.blocks[i]));
            var block = net.minecraft.registry.Registries.BLOCK.get(net.minecraft.util.Identifier.of(parsed.name()));
            net.minecraft.block.BlockState state = block.getDefaultState();
            for (var entry : parsed.props().entrySet()) {
                var property = state.getBlock().getStateManager().getProperty(entry.getKey());
                if (property != null) {
                    var value = property.parse(entry.getValue());
                    if (value.isPresent()) state = setProperty(state, property, value.get());
                }
            }
            return state;
        } catch (RuntimeException ex) { return null; }
    }

    @SuppressWarnings({"rawtypes", "unchecked"})
    private static net.minecraft.block.BlockState setProperty(net.minecraft.block.BlockState state, net.minecraft.state.property.Property property, Object value) {
        return state.with(property, (Comparable) value);
    }

    /** Per-schematic palette caches so the hot loop never parses strings. */''')
renderer.write_text(r)

for p in [Path("architect/gradle.properties"), Path("gradle.properties")]:
    if p.exists():
        t = p.read_text().replace("mod_version=0.1.0", "mod_version=0.2.0")
        p.write_text(t)
for p in [Path("architect/src/main/resources/fabric.mod.json"), Path("src/main/resources/fabric.mod.json")]:
    if p.exists():
        t = p.read_text().replace('"version": "0.1.0"', '"version": "0.2.0"')
        p.write_text(t)

print("Patched ARCHITECT v0.2 sources")
