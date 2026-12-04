import type { Method as MethodType } from "@acc/api/methods/types";
import type { Parameters as ParametersType } from "@acc/api/parameters/types";

import { handleApiError } from "@acc/api/base";
import { isMissingHydrogens } from "@acc/api/compute/compute";
import { Calculations } from "@acc/components/setup/calculations";
import { Method } from "@acc/components/setup/method/method";
import { Parameters } from "@acc/components/setup/parameters/parameters";
import { MissingHydrogensWarning } from "@acc/components/shared/alerts/missing-hydrogen-warning";
import { Busy } from "@acc/components/shared/busy";
import { Button } from "@acc/components/ui/button";
import { Card } from "@acc/components/ui/card";
import { Form } from "@acc/components/ui/form";
import { ScrollArea } from "@acc/components/ui/scroll-area";
import { Separator } from "@acc/components/ui/separator";
import { useComputationMutations } from "@acc/lib/hooks/mutations/use-calculations";
import { useSuitableMethodsQuery } from "@acc/lib/hooks/queries/use-calculations";
import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useNavigate } from "react-router";
import { toast } from "sonner";
import { z } from "zod";

const setupSchema = z.object({
  computations: z.array(
    z.object({
      method: z.custom<MethodType>(),
      parameters: z.custom<ParametersType>().optional(),
    })
  ),
});

export type SetupFormType = z.infer<typeof setupSchema>;

export type SetupProps = {
  computationId: string;
  // Start with the methods the computation calculated last, to add more to them.
  addToCalculated?: boolean;
};

export const Setup = ({ computationId, addToCalculated }: SetupProps) => {
  const navigate = useNavigate();

  const {
    data: suitableMethods,
    isPending,
    isFetching,
    isError,
    error,
  } = useSuitableMethodsQuery(computationId, addToCalculated);
  const { computeMutation } = useComputationMutations();

  const [currentMethod, setCurrentMethod] = useState<MethodType | undefined>(
    suitableMethods?.methods?.[0]
  );
  const [currentParameters, setCurrentParameters] = useState<ParametersType>();

  const form = useForm<SetupFormType>({
    resolver: zodResolver(setupSchema),
    defaultValues: {
      computations: [],
    },
  });
  const computations = useWatch({
    control: form.control,
    name: "computations",
  });

  const onSubmit = async (data: SetupFormType) => {
    await computeMutation.mutateAsync(
      {
        computationId,
        fileHashes: [],
        configs: data.computations.map(({ method, parameters }) => ({
          method: method.internalName,
          parameters: parameters?.internalName,
        })),
      },
      {
        onError: (error) => toast.error(handleApiError(error)),
        onSuccess: () => {
          void navigate({
            pathname: "/results",
            search: `?comp_id=${computationId}`,
          });
        },
      }
    );
  };

  const onAddToCalculation = () => {
    if (!currentMethod) {
      return;
    }
    if (currentMethod.hasParameters && !currentParameters) {
      return;
    }

    const computations = form.getValues("computations");
    if (
      computations.find(
        ({ method, parameters }) =>
          method.internalName === currentMethod.internalName &&
          parameters?.internalName === currentParameters?.internalName
      )
    ) {
      return;
    }

    form.setValue("computations", [
      ...form.getValues("computations"),
      {
        method: currentMethod,
        parameters: currentParameters,
      },
    ]);
  };

  const onMethodChange = (method: string) => {
    if (suitableMethods) {
      setCurrentMethod(() =>
        suitableMethods.methods.find((m) => m.internalName === method)
      );
      setCurrentParameters(() => suitableMethods.parameters[method]?.[0]);
    }
  };

  useEffect(() => {
    const defaultMethod = suitableMethods?.methods[0];
    if (suitableMethods && defaultMethod?.hasParameters) {
      setCurrentParameters(
        () => suitableMethods.parameters[defaultMethod.internalName]?.[0]
      );
    }
    setCurrentMethod(() => defaultMethod);
  }, [suitableMethods]);

  const calculatedListed = useRef(false);
  useEffect(() => {
    // Not from a cached answer: it may list an earlier calculation.
    if (
      !addToCalculated ||
      !suitableMethods ||
      isFetching ||
      calculatedListed.current
    ) {
      return;
    }
    calculatedListed.current = true;

    const listed = suitableMethods.calculated.flatMap((calculated) => {
      const method = suitableMethods.methods.find(
        (m) => m.internalName === calculated.method
      );
      const parameters = suitableMethods.parameters[calculated.method]?.find(
        (p) => p.internalName === calculated.parameters
      );
      // One that is not offered for all files, or not any more, is left out.
      if (!method || (calculated.parameters && !parameters)) {
        return [];
      }
      return [{ method, parameters }];
    });
    form.setValue("computations", listed);
    if (listed.length < suitableMethods.calculated.length) {
      toast.warning(
        "Some calculations of the current results are not listed, because they are not available for all files. The new results will not have them."
      );
    }
  }, [suitableMethods, isFetching]);

  useEffect(() => {
    if (isError) {
      void navigate("/");
      // The API says why no method can be suggested, such as a file ACC cannot show.
      toast.error(handleApiError(error));
    }
  }, [isError]);

  return (
    <main className="mx-auto w-full selection:text-white selection:bg-primary mb-12">
      <ScrollArea type="auto" className="h-full">
        <Card className="w-4/5 rounded-none shadow-xl mx-auto p-4 max-w-content mt-12 flex flex-col relative">
          <Busy isBusy={computeMutation.isPending || isPending}>
            {computeMutation.isPending && "Computing charges..."}
            {isPending && "Loading suitable methods..."}
          </Busy>
          <h2 className="text-3xl text-primary font-bold mb-2 md:text-5xl">
            Computation Settings
          </h2>
          <p className="text-sm text-foreground/50">
            Note that the list of methods and parameters shows only suitable
            combinations for given input structures. See the complete list of
            parameters.
          </p>
          {addToCalculated && (
            <p className="text-sm text-foreground/50">
              The calculations of the current results are listed below. Add
              others to get them all in the new results.
            </p>
          )}

          {isMissingHydrogens(suitableMethods?.warnings) && (
            <MissingHydrogensWarning />
          )}

          <Form {...form}>
            <form onSubmit={form.handleSubmit(onSubmit)}>
              <div className="grid grid-cols-1 xxl:grid-cols-2 gap-4">
                {suitableMethods && (
                  <>
                    <Method
                      currentMethod={currentMethod}
                      suitableMethods={suitableMethods}
                      onMethodChange={onMethodChange}
                    />
                    <Parameters
                      currentParameters={currentParameters}
                      parametersList={
                        suitableMethods.parameters[
                          currentMethod?.internalName ?? ""
                        ] ?? []
                      }
                      onParametersChange={setCurrentParameters}
                    />
                  </>
                )}
              </div>
              <Button
                type="button"
                className="mt-4 self-start"
                variant={"secondary"}
                onClick={onAddToCalculation}
              >
                Add To Calculation
              </Button>
              <Separator className="my-4" />
              <Calculations />
              <div className="self-start mt-4">
                <Button
                  type="submit"
                  className="mr-4"
                  disabled={!computations.length}
                >
                  Compute
                </Button>
                <Button
                  type="button"
                  variant={"secondary"}
                  onClick={() =>
                    navigate(
                      addToCalculated
                        ? `/results?comp_id=${computationId}`
                        : "/"
                    )
                  }
                >
                  Back
                </Button>
              </div>
            </form>
          </Form>
        </Card>
      </ScrollArea>
    </main>
  );
};
