# Box Joint

This is an [Autodesk Fusion 360](https://www.autodesk.com/products/fusion-360/overview) [Add-In](https://apps.autodesk.com/FUSION/en/Detail/Index?id=3675336968156301217) for creating CNC friendly box/finger joints.

## Editable Feature

The Box Joint appears as a single Feature in the Timeline.

* The Box Joint Feature can be edited after creation just like any other built-in feature.
* The joint will be automatically recomputed if any of the dependent bodies earlier in the Timeline are changed.

## CNC Friendly

The joint has been designed to be cuttable on a CNC machine.

* Can be cut flat from a single side on an 3-axis CNC machine.
* No voids are visible even though inside corners are rounded.

## Screen Shots

![BoxJoint1](https://github.com/EvilHacker/BoxJoint/assets/6175398/30556d0e-5731-4d13-a690-e96b2998a220)

![BoxJoint2](https://github.com/EvilHacker/BoxJoint/assets/6175398/3521f3d9-5d79-48d2-96bd-85b8eeb5541f)

![BoxJoint3](https://github.com/EvilHacker/BoxJoint/assets/6175398/80d32152-d66f-4f07-979a-e63abc7cafd5)

![BoxJoint4](https://github.com/EvilHacker/BoxJoint/assets/6175398/05f251b6-883c-4303-a9a6-cdd9a2b7ca23)

## Installation

This Add-In can be installed by either:

* Downloading and running the installer from the [Fusion 360 App Store](https://apps.autodesk.com/FUSION/en/Detail/Index?id=3675336968156301217).
* Using [GitHubToFusion360](https://apps.autodesk.com/FUSION/en/Detail/Index?id=789800822168335025). Paste the github link `https://github.com/EvilHacker/BoxJoint` into the [GitHubToFusion360](https://apps.autodesk.com/FUSION/en/Detail/Index?id=789800822168335025) Add-In.
* Downloading the Add-In [zip file](https://codeload.github.com/EvilHacker/BoxJoint/zip/refs/heads/main) from github and extracting it to:
	* `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns` (Mac OS)
	* `%appdata%\Autodesk\Autodesk Fusion 360\API\AddIns` (Windows)

## Usage

The Add-In can be found in the `DESIGN` Workspace, `SOLID` tab, `MODIFY` panel.

Start by creating a model with simple [butt joints](https://en.wikipedia.org/wiki/Butt_joint). Bodies to be joined should contact each other at a planar surface. Multiple bodies can be butted up against each other at any angle to form a box-like structure.

To create a Box Joint, open the Box Joint Add-In and select the outside faces of the bodies to join. A Box Joint will be created between every pair of bodies that butt up against each other.

A Box Joint feature can be modified at any time by selecting it in the timeline and choosing "Edit Feature".

## Parameters

### Fingers

![Fingers, Margin and Finger Ratio](docs/images/fingers.svg)

* **Min Fingers** / **Max Fingers** — the fewest/most fingers a joint is allowed to have (always an odd number). If a pair of faces is too short to fit at least Min Fingers, no joint is created for that pair.
* **Min Finger Width** / **Max Finger Width** — the narrowest/widest a finger is allowed to be. The finger count is chosen automatically, between Min Fingers and Max Fingers, so that finger widths stay within this range while filling the available length as evenly as possible.
* **Finger Ratio** — splits the joint length between its two interleaved sets of fingers. `0.5` makes both sets the same width; moving away from `0.5` widens one set and narrows the other.
* **Margin** — uncut length left at each end of the joint, near the outer corners, before the first and after the last finger. Applied evenly to both ends.

### Clearance

![Axial vs Lateral Clearance](docs/images/clearance.svg)

These two parameters both loosen the fit between mating fingers, but in different directions, and are easy to mix up:

* **Axial Clearance** — gap added along the length of each finger (the direction fingers are spaced side by side along the joint), split evenly on both sides of every finger. Prevents a tight interference fit lengthwise.
* **Lateral Clearance** — gap added in the other in-plane direction: how far a finger's tip sits from the back wall of its socket, measured from the joint's inner corner. Prevents a tight fit front-to-back instead of side-to-side.

### Half Blind Joint

![Half Blind Joint](docs/images/half-blind.svg)

A half-blind joint stops the fingers short of one face, so the joint is hidden from that side (like a drawer front).

* **Enabled** — turns half-blind cutting on. When off, fingers are cut all the way through.
* **Blind Depth** — whether the depth below is a **Percentage** of the material thickness or an **Absolute** distance.
* **Blind Depth Percent** / **Blind Depth Absolute** — how much of the material thickness stays uncut near the visible face, hiding the joint from that side.
* **Tip Clearance** — an optional gap (default `0`) left between the tip of each finger and the bottom of its cavity, so the finger doesn't have to bottom out to seat fully.

## Example Designs

* [Box ![Box](https://github.com/EvilHacker/BoxJoint/assets/6175398/9ea6beee-c7d9-4b69-b2e3-c20a67efa259)
](https://a360.co/3RRLTNm)
* [Flowerpot ![Flowerpot](https://github.com/EvilHacker/BoxJoint/assets/6175398/25d318fb-cdb7-48fb-8cc1-2877b58a4955)
](https://a360.co/3vydzPO)
