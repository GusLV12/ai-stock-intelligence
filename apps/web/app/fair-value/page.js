import FairValueLab from "./FairValueLab";
import Multiples from "./Multiples";

export const metadata = { title: "Fair Value Lab · AI Stock Intelligence" };

export default function FairValuePage() {
  return <FairValueLab multiples={<Multiples />} />;
}
