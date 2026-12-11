# Print a phone mount for the ultraArm P340

Hold a phone upright at the tip of an Elephant Robotics ultraArm P340 with two 3D-printed parts. The screen faces the arm, whose tip then [hides the middle of it](#load-and-limits). The mount slides into the slot on the arm's tip and carries a spring phone holder.

> **Use at your own risk.** The [notice for the hardware guides](README.md) applies to this page and its models.

**Fit and strength are unverified on a real arm.** [Measure your parts](#measure-before-you-print) first.

To move the arm from a scenario, see [ultraArm](ultraarm.md).

## Prerequisites

- An [ultraArm P340](https://www.switch-science.com/products/8976) with nothing in the slot on its tip.
- A phone 70 to 73 mm wide. The design assumes at most 250 g with its case.
- A 3D printer.
- The parts in the bill of materials.

## Bill of materials

Every part except the holder comes from one shop in Akihabara, Tokyo: the [Sengoku Densho main store](https://www.sengoku.co.jp/shop_01.html). Each floor link opens the part in the shop's online store. Check the stock there before you go.

| Part | Quantity | Use | Where to buy |
|---|---|---|---|
| Spring phone holder, 65 × 36 × 25 mm when closed | 1 | Grips the phone | [Online](https://amzn.asia/d/00Nn9pQf) |
| 1/4-20 × 1/2 inch socket head bolt | 2 | Holder to bracket | [Floor 2, shelf 16](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6H4V) |
| M6 washer, 13 mm wide and 1 mm thick | 4 | Holder to bracket, one or two per bolt | [Floor 2, shelf 6](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6EDM) |
| M4 × 16 socket head bolt | 2 | Foot to bracket | [Floor 2](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6FSP) |
| M4 hex nut | 2 | Foot to bracket | [Floor 2, shelf 6](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6EDB) |
| Poly Ethylene Terephthalate Glycol (PETG) filament, 1 kg | 1 | Printed parts | [Floor 1](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6LTN) |
| Hex key, 3/16 inch | 1 | Turns the 1/4-inch bolts | [Floor 2](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6TMK) |
| Hex key that fits the M4 bolts | 1 | Turns the M4 bolts | Floor 2 |

- The holder needs two 1/4-inch threads. One sits in the middle of its back, the other in the end of its fixed jaw.
- The online store sells the M6 washer and the M4 hex nut in lots of ten or more.
- Do not buy the hex bolts marked `W1/4-20`. Their Whitworth thread differs from the holder's.

## What is in the folder

The files sit in the `ultraarm-phone-mount/` subfolder. Each `.stl` file is already in its print orientation.

| File | Role |
|---|---|
| [`fit-gauge.stl`](ultraarm-phone-mount/fit-gauge.stl) | A small test piece for the arm's slot. Print it first. |
| [`bracket.stl`](ultraarm-phone-mount/bracket.stl) | The bracket. It plugs into the arm and reaches around the phone to the holder. |
| [`foot.stl`](ultraarm-phone-mount/foot.stl) | The plate under the arm's tip. It keeps the bracket from lifting out. |
| [`phone-mount.f3d`](ultraarm-phone-mount/phone-mount.f3d) | The editable design, as an Autodesk Fusion archive. |
| [`phone-mount.step`](ultraarm-phone-mount/phone-mount.step) | The same design for other modeling tools. |

Both design files also hold reference shapes for the arm's tip, the holder, and the phone. Do not print those shapes.

![The bracket on the arm's tip, with the phone and the holder drawn transparent](ultraarm-phone-mount/assembly.jpg)

## Measure before you print

Compare your parts with the values below. Edit the design when a value differs.

| Dimension | Design value | Source |
|---|---|---|
| Slot in the arm's tip: width, thickness, depth | 30, 8, and 17.9 mm | [Vendor drawing](https://docs.elephantrobotics.com/docs/ultraArm-en/1-BriefIntroduction/2-Product/1-UltraArmP340/1-IntroductionToProductParameters.html) |
| Gap in the tip's front face that leads into the slot: width | 8 mm | [Vendor drawing](https://docs.elephantrobotics.com/docs/ultraArm-en/1-BriefIntroduction/2-Product/1-UltraArmP340/1-IntroductionToProductParameters.html) |
| Front face of the tip to the slot | 5.8 mm | Scaled from the drawing |
| Height of the tip | 22 mm | Scaled from the drawing |
| Holder's back thread to its fixed-jaw end | 32.5 mm, adjustable by 3 mm each way | Photo |
| Holder's jaw thread to its back | 12 mm, adjustable by 3 mm each way | Photo |
| Depth of the holder's threads | At least 6 mm | Assumed |

## Print the parts

1. Print `fit-gauge.stl` and slide it into the arm's slot from above. It must go in by hand and seat on top of the tip without play. When it binds or leaves play, correct the slot's dimensions in the design. Export all three parts again, then reprint the gauge.
2. Print `bracket.stl` and `foot.stl` with five or six walls and an infill of 40 percent or more. Keep the orientation in the files. The layers then run along the load and not across it.

The design aims to print without supports. Check the slicer's preview over the bolt slots.

## Assemble the mount

1. Push one M4 nut into each of the two slots on the front wall of the bracket.
2. Slide the bracket into the arm's slot from above, until its top plate rests on the tip.
3. Hold the foot under the tip. Drive one M4 bolt up into each nut.

   ![The foot under the arm's tip, with its two bolt openings](ultraarm-phone-mount/below.jpg)

4. Set the holder in the corner of the bracket, with its upper edge against the lip.
5. Fasten the holder with one 1/4-inch bolt and washer through the back, and one through the side. When a bolt bottoms out before it grips, add a second washer.
6. Clamp the phone. Pull it by hand in each direction. Neither the phone nor the bracket must shift.

## Load and limits

- The arm [carries 650 g](https://docs.elephantrobotics.com/docs/ultraArm-en/1-BriefIntroduction/2-Product/1-UltraArmP340/1-IntroductionToProductParameters.html). The two printed parts weigh about 125 g when solid, in PETG. With a 250 g phone, the holder and the fasteners can weigh about 275 g.
- A hand calculation puts the peak stress at about 21 MPa, in the neck of the plug. It assumes the full 650 g and six times gravity.
- PETG holds about 40 MPa along its layers. The margin is about 1.9. Treat the margin as unverified: no simulation or load test backs it.
- The arm's tip and the bracket hide the middle of the screen from the arm's side.
- The phone reaches about 70 mm below the arm's tip. The limits in the [bridge](ultraarm-bridge/arm_bridge.py) do not account for the phone. Tighten `JOINT_LIMITS`, and raise the lower `z` value in `COORD_LIMITS`. A `move_angles` request never checks `COORD_LIMITS`. Homing checks neither, so clear the space around the arm first. Make the first moves at low speed.
