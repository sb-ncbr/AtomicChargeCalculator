import { handleApiError } from "@acc/api/base";
import { getCalculations } from "@acc/api/calculations/calculations";
import {
  getAvailableMethods,
  getSuitableMethods,
} from "@acc/api/methods/methods";
import { getAvailableParameters } from "@acc/api/parameters/parameters";
import { CalculationsFilters } from "@acc/api/types";
import { useQuery } from "@tanstack/react-query";
import { toast } from "sonner";

export const useCalculationsQuery = (filters: CalculationsFilters) => {
  return useQuery({
    queryKey: ["calculations", "list", filters],
    queryFn: async () => {
      try {
        return await getCalculations(filters);
      } catch (error) {
        toast.error(handleApiError(error));
        throw error;
      }
    },
    retryDelay: 5000,
  });
};

export const useSuitableMethodsQuery = (
  computationId: string,
  // Ask again even when the answer is cached: it lists what the computation calculated
  // last, which another tab may have changed.
  fresh = false
) => {
  return useQuery({
    queryKey: ["suitable-methods", computationId],
    queryFn: async () => await getSuitableMethods(computationId),
    ...(fresh ? { refetchOnMount: "always" as const } : {}),
  });
};

export const useAvailableMethodsQuery = () => {
  return useQuery({
    queryKey: ["available-methods"],
    queryFn: async () => await getAvailableMethods(),
    staleTime: Infinity,
  });
};

export const useAvailableParametersQuery = (method: string) => {
  return useQuery({
    queryKey: ["available-parameters", method],
    queryFn: async () => {
      if (method) {
        return await getAvailableParameters(method);
      }

      return [];
    },
    staleTime: Infinity,
    refetchOnMount: false,
  });
};
