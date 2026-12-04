import { handleApiError } from "@acc/api/base";
import { Busy } from "@acc/components/shared/busy";
import { Button } from "@acc/components/ui/button";
import { useControlsContext } from "@acc/lib/hooks/contexts/use-controls-context";
import { useComputationMutations } from "@acc/lib/hooks/mutations/use-calculations";
import {
  useAvailableMethodsQuery,
  useAvailableParametersQuery,
} from "@acc/lib/hooks/queries/use-calculations";
import { downloadBlob } from "@acc/lib/utils";
import MolstarPartialCharges from "@acc/lib/viewer/viewer";
import { HTMLAttributes, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { toast } from "sonner";

import { Separator } from "../../ui/separator";
import { MolstarChargesetControls } from "./chargeset-controls";
import { MolstarColoringControls } from "./coloring-controls";
import { MolstarStructureControls } from "./structure-controls";
import { MolstarViewControls } from "./view-controls";

export type ControlsProps = {
  computationId: string;
  molstar: MolstarPartialCharges;
  molecules: string[];
} & HTMLAttributes<HTMLElement>;

export const Controls = ({
  computationId,
  molstar,
  molecules,
}: ControlsProps) => {
  const context = useControlsContext(molstar);
  const navigate = useNavigate();

  const [mmcifLoaded, setMmcifLoaded] = useState<boolean>(false);

  const [names, setNames] = useState({ method: "", params: "" });
  const [total, setTotal] = useState<number>();

  const { data: availableMethods, isPending: isMethodsPending } =
    useAvailableMethodsQuery();
  const {
    data: availableParameters,
    refetch: refetchAvailableParameters,
    isRefetching: isParametersPending,
  } = useAvailableParametersQuery(names.method);
  const { loadMmcifMutation, downloadMutation } = useComputationMutations();

  const loadMolecule = async (molecule: string) => {
    await loadMmcifMutation.mutateAsync(
      { molstar, computationId, molecule },
      {
        onError: (error) => toast.error(handleApiError(error)),
        onSuccess: async () => {
          // A molecule lists only the charge sets calculated for it, so a set has
          // another number or is missing in another molecule. The selected set is
          // kept when the molecule has it; otherwise the first set is shown.
          const methodNames = molstar.charges.getMethodNames();
          const selected =
            context.get.methodNames?.[context.get.currentTypeId - 1];
          const typeId = selected ? methodNames.indexOf(selected) + 1 : 0;
          context.set.methodNames(methodNames);
          await context.set.typeId(typeId || 1);
          await context.set.coloringType("charges");
          await context.set.maxValue(molstar.charges.getMaxCharge());
          setMmcifLoaded(true);
        },
      }
    );
  };

  const downloadCharges = async () => {
    await downloadMutation.mutateAsync(computationId, {
      onError: (error) => toast.error(handleApiError(error)),
      onSuccess: (data) => downloadBlob(data, "charges.zip"),
    });
  };

  useEffect(() => {
    if (!molstar || !molecules?.length) return;

    const firstMolecule = molecules[0];
    context.set.structure(firstMolecule);
    void loadMolecule(firstMolecule);
  }, [molstar, molecules]);

  useEffect(() => {
    const name = context.get.methodNames?.[context.get.currentTypeId - 1];
    const [method, params] = name?.split("/") ?? ["", ""];
    setNames((prev) => {
      if (method && method !== prev.method) {
        void refetchAvailableParameters();
      }
      return { method, params };
    });
    // Of the shown structure in the selected charge set; both get here.
    try {
      setTotal(name ? molstar.charges.getTotalCharge() : undefined);
    } catch {
      setTotal(undefined);
    }
  }, [context.get.currentTypeId, context.get.methodNames]);

  return (
    <>
      <Busy isBusy={isMethodsPending || isParametersPending} />
      <div className="flex flex-col justify-between items-stretch sm:flex-row sm:items-center">
        <div>
          <div className="flex gap-2">
            <h3 className="font-bold">Method:</h3>
            <span>
              {availableMethods?.find((m) => m.internalName === names.method)
                ?.name || names.method}
            </span>
          </div>
          <div className="flex gap-2">
            <h3 className="font-bold">Parameters:</h3>
            <span>
              {availableParameters?.find((p) => p.internalName === names.params)
                ?.fullName || names.params}
            </span>
          </div>
          {total !== undefined && (
            <div className="flex gap-2">
              <h3 className="font-bold">Total charge:</h3>
              <span>{total > 0 ? `+${total}` : total}</span>
            </div>
          )}
        </div>
        <div className="mt-2 sm:mt-0 flex gap-2">
          {!computationId.startsWith("examples/") && (
            <Button
              variant={"secondary"}
              title="Calculate charges with more methods"
              onClick={() =>
                navigate({
                  pathname: "/setup",
                  search: `?comp_id=${computationId}&add=true`,
                })
              }
            >
              Add Charges
            </Button>
          )}
          <Button
            variant={"secondary"}
            onClick={downloadCharges}
            className="relative"
            disabled={downloadMutation.isPending}
          >
            <Busy isBusy={downloadMutation.isPending} className="text-black" />
            Download
          </Button>
        </div>
      </div>
      <Separator className="my-4" />
      {mmcifLoaded && (
        <div className="grid grid-cols-1 lg:grid-cols-2 xxl:grid-cols-3 gap-4">
          <div className="grid gap-4 grid-cols-1 md:grid-cols-2">
            <MolstarStructureControls
              molstar={molstar}
              molecules={molecules}
              onStructureSelect={loadMolecule}
            />
            <MolstarChargesetControls molstar={molstar} />
          </div>
          <MolstarViewControls
            molstar={molstar}
            computationId={computationId}
          />
          <MolstarColoringControls molstar={molstar} />
        </div>
      )}
    </>
  );
};
