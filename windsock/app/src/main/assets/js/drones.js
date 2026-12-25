// Starting points only: the label on the drone and its manual decide. Wind limits are the makers' figures, in m/s.
export const DRONES = [
  { name: "DJI Neo", cls: "C0", grams: 135, wind: 8 },
  { name: "DJI Flip", cls: "C0", grams: 249, wind: 10.7 },
  { name: "DJI Mini 3", cls: "C0", grams: 248, wind: 10.7 },
  { name: "DJI Mini 4 Pro", cls: "C0", grams: 249, wind: 10.7 },
  { name: "DJI Mini 5 Pro", cls: "C0", grams: 249, wind: 12 },
  { name: "DJI Avata 2", cls: "C1", grams: 377, wind: 10.7 },
  { name: "DJI Air 3", cls: "C1", grams: 720, wind: 12 },
  { name: "DJI Air 3S", cls: "C1", grams: 724, wind: 12 },
  { name: "DJI Mavic 3 Classic", cls: "C1", grams: 895, wind: 12 },
  { name: "DJI Mavic 3 Pro", cls: "C2", grams: 958, wind: 12 },
  { name: "DJI Mavic 4 Pro", cls: "C2", grams: 1063, wind: 12 },
];
export const CLASSES = ["none", "C0", "C1", "C2", "C3", "C4", "UK0", "UK1", "UK2", "UK3", "UK4"];
